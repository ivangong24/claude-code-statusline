#!/usr/bin/env python3
"""Claude Code status line.

Reads the session JSON that Claude Code sends on stdin and prints a two-line,
width-aware status bar:

  ◆ Opus 5 ·high ⚡ │ 📁 ~/code/app │ 🌿 main +2 ~3 ?1 ↑1 │ +156 -23 │ PR #42
  [██████░░░░░░] 48% 96k/200k │ cache 91% │ 5h 24% ↻1h42m │ 7d 41% │ $0.42 · $14.64/d │ up 12m │ 14:32

Design notes:
  * stdlib only, no `jq`/`ccusage`/network -- runs on every UI event (300ms
    debounce), so it stays cheap: git is queried at most once per GIT_TTL
    seconds via an on-disk cache, and toolchain detection is file reads only.
  * segments are dropped by priority when the terminal is too narrow.
  * any unexpected error degrades to a minimal line instead of breaking the UI.

Test locally:  python3 ~/.claude/statusline.py --demo
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

# ---------------------------------------------------------------- config -----

CFG = {
    "two_lines": True,        # False -> single line (segments dropped sooner)
    "show_toolchain": True,   # python/node/R/rust/go env hints
    "show_clock": True,
    "show_daily_cost": True,  # aggregated across sessions via a local ledger
    "bar_width": 12,          # context window gauge width in cells
    "git_ttl": 1.5,           # seconds to cache git state
    "toolchain_ttl": 30.0,    # seconds to cache toolchain detection
    "separator": " │ ",
    "home_tilde": True,       # abbreviate $HOME as ~
    "max_path_parts": 3,      # trailing path components to show
}

STATE_FILE = os.path.expanduser("~/.claude/statusline-state.json")

# ----------------------------------------------------------------- color -----

NO_COLOR = bool(os.environ.get("NO_COLOR"))

# 256-color palette (kept readable on both light and dark terminals).
FG = {
    "model": "141",
    "agent": "177",
    "dir": "75",
    "repo": "67",
    "branch": "114",
    "staged": "78",
    "dirty": "179",
    "untracked": "245",
    "conflict": "203",
    "ahead": "80",
    "added": "78",
    "removed": "174",
    "pr": "111",
    "ok": "114",
    "warn": "221",
    "hot": "208",
    "crit": "203",
    "cost": "108",
    "daily": "180",
    "time": "109",
    "dim": "244",
    "sep": "239",
    "vim": "215",
}


def paint(text, key, bold=False):
    if NO_COLOR or not key:
        return text
    pre = "\033[1m" if bold else ""
    return "%s\033[38;5;%sm%s\033[0m" % (pre, FG[key], text)


# ----------------------------------------------------------------- width -----

# Only glyphs that are reliably double-width in terminals are listed; every
# other character used by this script is single-width.
WIDE = set("📁🌿🧠⚡🔀📊🐍🦀🐹⬢💰")


def vwidth(plain):
    return sum(2 if ch in WIDE else 1 for ch in plain)


class Seg(object):
    """One status segment: styled text, plain text (for width), drop priority.

    Higher priority survives longer when the line has to be trimmed.
    """

    __slots__ = ("styled", "plain", "prio")

    def __init__(self, styled, plain, prio):
        self.styled = styled
        self.plain = plain
        self.prio = prio

    @property
    def width(self):
        return vwidth(self.plain)


def fit(segs, columns):
    """Drop the lowest-priority segments until the line fits `columns`."""
    segs = [s for s in segs if s.plain]
    sep_w = vwidth(CFG["separator"])

    def total(items):
        if not items:
            return 0
        return sum(s.width for s in items) + sep_w * (len(items) - 1)

    keep = list(segs)
    while keep and columns > 0 and total(keep) > columns:
        victim = min(range(len(keep)), key=lambda i: (keep[i].prio, -i))
        keep.pop(victim)
    sep = paint(CFG["separator"], "sep")
    return sep.join(s.styled for s in keep)


# ---------------------------------------------------------------- format -----

def fmt_tokens(n):
    n = int(n or 0)
    if n >= 1000000:
        return "%.1fM" % (n / 1000000.0)
    if n >= 1000:
        return "%dk" % (n // 1000)
    return str(n)


def fmt_cost(v):
    v = float(v or 0.0)
    if v >= 100:
        return "$%.0f" % v
    if v >= 10:
        return "$%.2f" % v
    return "$%.3f" % v if v < 0.1 else "$%.2f" % v


def fmt_dur(seconds):
    s = int(max(0, seconds))
    if s < 60:
        return "%ds" % s
    if s < 3600:
        return "%dm" % (s // 60)
    h, m = divmod(s // 60, 60)
    return "%dh%02dm" % (h, m)


def heat(pct):
    """Color key for a 0-100 "fullness" value."""
    if pct >= 90:
        return "crit"
    if pct >= 75:
        return "hot"
    if pct >= 50:
        return "warn"
    return "ok"


def short_path(cwd, project_dir, repo_name=None):
    """Prefer a project-anchored path (`repo/sub/dir`) over a deep absolute one."""
    path = cwd or project_dir or os.getcwd()
    home = os.path.expanduser("~")
    anchor = None

    # Inside the project the useful information is the project name plus where
    # we are within it, not the absolute prefix.
    if project_dir and (path == project_dir or path.startswith(project_dir + os.sep)):
        anchor = repo_name or os.path.basename(project_dir.rstrip(os.sep)) or project_dir
        rel = path[len(project_dir):].strip(os.sep)
        disp = anchor + (os.sep + rel if rel else "")
    elif CFG["home_tilde"] and path == home:
        return "~"
    elif CFG["home_tilde"] and path.startswith(home + os.sep):
        disp = "~" + path[len(home):]
    else:
        disp = path

    parts = [p for p in disp.split(os.sep) if p]
    keep = CFG["max_path_parts"]
    if len(parts) > keep:
        if anchor and disp.startswith(anchor):
            # Keep the project name, elide the middle: repo/…/leaf
            disp = os.sep.join([anchor, "…"] + parts[-(keep - 1):])
        else:
            prefix = "~/" if disp.startswith("~") else ".../"
            disp = prefix + os.sep.join(parts[-keep:])
    # Guard against pathologically long single components (uuid-ish dirs).
    return disp if len(disp) <= 40 else "…" + disp[-39:]


# ----------------------------------------------------------------- cache -----

def cache_path(tag, key):
    digest = hashlib.md5(key.encode("utf-8", "replace")).hexdigest()[:12]
    d = os.path.join(tempfile.gettempdir(), "claude-statusline-%d" % os.getuid())
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        return None
    return os.path.join(d, "%s-%s.json" % (tag, digest))


def cached(tag, key, ttl, producer):
    path = cache_path(tag, key)
    now = time.time()
    if path:
        try:
            st = os.stat(path)
            if now - st.st_mtime < ttl:
                with open(path, "r") as fh:
                    return json.load(fh)
        except (OSError, ValueError):
            pass
    value = producer()
    if path:
        try:
            tmp = "%s.%d.tmp" % (path, os.getpid())
            with open(tmp, "w") as fh:
                json.dump(value, fh)
            os.replace(tmp, path)
        except OSError:
            pass
    return value


def write_json_atomic(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with open(tmp, "w") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
    except OSError:
        pass


# ------------------------------------------------------------------- git -----

def run(args, cwd, timeout=1.5):
    try:
        out = subprocess.run(
            args, cwd=cwd, timeout=timeout,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.decode("utf-8", "replace")


def stash_count(git_dir):
    """Count stash entries by reading the reflog -- cheaper than `git stash list`."""
    if not git_dir:
        return 0
    try:
        with open(os.path.join(git_dir, "logs", "refs", "stash"), "rb") as fh:
            return sum(1 for line in fh if line.strip())
    except OSError:
        return 0


def probe_git(cwd):
    """One porcelain=v2 call gives branch, upstream divergence and file states."""
    info = {"repo": False}
    txt = run(["git", "status", "--porcelain=v2", "--branch"], cwd)
    if txt is None:
        return info

    info["repo"] = True
    staged = dirty = untracked = conflict = 0
    branch = None
    oid = None
    ahead = behind = 0

    for line in txt.splitlines():
        if not line:
            continue
        head = line[0]
        if head == "#":
            parts = line.split()
            if len(parts) >= 3 and parts[1] == "branch.head":
                branch = parts[2]
            elif len(parts) >= 3 and parts[1] == "branch.oid":
                oid = parts[2]
            elif len(parts) >= 4 and parts[1] == "branch.ab":
                try:
                    ahead = int(parts[2])
                    behind = -int(parts[3])
                except ValueError:
                    pass
        elif head in ("1", "2"):
            xy = line.split(" ", 2)[1] if " " in line else ".."
            if xy[0] != ".":
                staged += 1
            if len(xy) > 1 and xy[1] != ".":
                dirty += 1
        elif head == "u":
            conflict += 1
        elif head == "?":
            untracked += 1

    if branch == "(detached)":
        branch = "@" + (oid or "?")[:7]
    info.update({
        "branch": branch, "staged": staged, "dirty": dirty,
        "untracked": untracked, "conflict": conflict,
        "ahead": ahead, "behind": behind,
    })

    git_dir = run(["git", "rev-parse", "--absolute-git-dir"], cwd)
    info["stash"] = stash_count(git_dir.strip() if git_dir else None)
    return info


DEMO_MODE = False    # --demo: synthesize state, touch nothing on disk
GIT_OVERRIDE = None  # set by --demo so previews show a populated repo


def git_info(cwd):
    if GIT_OVERRIDE is not None:
        return GIT_OVERRIDE
    if not cwd or not os.path.isdir(cwd):
        return {"repo": False}
    return cached("git", cwd, CFG["git_ttl"], lambda: probe_git(cwd))


# ------------------------------------------------------------- toolchain -----

def read_first_line(path, limit=64):
    try:
        with open(path, "r") as fh:
            return fh.readline(limit).strip()
    except OSError:
        return None


def probe_toolchain(cwd):
    """Detect the project toolchain from marker files only (no subprocesses)."""
    venv = os.environ.get("VIRTUAL_ENV") or os.environ.get("CONDA_DEFAULT_ENV")
    if venv:
        name = os.path.basename(venv.rstrip(os.sep))
        if name in ("venv", ".venv", "env"):
            name = os.path.basename(os.path.dirname(venv.rstrip(os.sep))) or name
        return "🐍 " + name

    checks = (
        (".python-version", "🐍 ", True),
        (".nvmrc", "⬢ ", True),
        ("renv.lock", "📊 R", False),
        ("DESCRIPTION", "📊 R", False),
        ("Cargo.toml", "🦀 rust", False),
        ("go.mod", "🐹 go", False),
        ("pyproject.toml", "🐍 py", False),
        ("package.json", "⬢ node", False),
    )
    d = cwd
    for _ in range(4):  # walk up a few levels, like most tool resolvers do
        for fname, label, use_content in checks:
            p = os.path.join(d, fname)
            if os.path.exists(p):
                if not use_content:
                    return label
                val = read_first_line(p)
                if val:
                    return label + val.lstrip("v")
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return None


def toolchain(cwd):
    if DEMO_MODE:
        return "🐍 3.12.1"
    if not CFG["show_toolchain"] or not cwd or not os.path.isdir(cwd):
        return None
    return cached("tool", cwd, CFG["toolchain_ttl"], lambda: probe_toolchain(cwd))


# ------------------------------------------------------------- cost ledger ---

def daily_cost(session_id, session_cost):
    """Sum today's cost across sessions, keyed by session id in a local ledger.

    Claude Code only reports the *current* session's cost, so accumulate it
    here. Keyed by session id, so /clear (which starts a new session and resets
    cost to $0) adds a row instead of losing the earlier spend.
    """
    if not CFG["show_daily_cost"] or not session_id:
        return None
    if DEMO_MODE:  # never let a preview write into the real ledger
        return float(session_cost or 0.0) * 5.8
    today = time.strftime("%Y-%m-%d")
    data = {}
    try:
        with open(STATE_FILE, "r") as fh:
            data = json.load(fh) or {}
    except (OSError, ValueError):
        data = {}

    days = data.get("days")
    if not isinstance(days, dict):
        days = {}
    day = days.get(today)
    if not isinstance(day, dict):
        day = {}

    cost = round(float(session_cost or 0.0), 6)
    changed = day.get(session_id) != cost
    day[session_id] = cost
    days[today] = day
    for old in sorted(days)[:-8]:  # keep roughly a week of history
        days.pop(old, None)
    if changed:
        data["days"] = days
        write_json_atomic(STATE_FILE, data)
    return sum(v for v in day.values() if isinstance(v, (int, float)))


# ---------------------------------------------------------------- segments ---

def bar(pct, width, key):
    filled = int(round(min(100.0, max(0.0, pct)) / 100.0 * width))
    return paint("█" * filled, key) + paint("░" * (width - filled), "dim")


def build_identity(d):
    """Line 1: who/where -- model, agent, directory, git, diff, PR."""
    segs = []
    model = (d.get("model") or {}).get("display_name") or "claude"
    label = "◆ " + model
    plain = label
    styled = paint(label, "model", bold=True)
    effort = (d.get("effort") or {}).get("level")
    if effort:
        plain += " ·" + effort
        styled += paint(" ·" + effort, "dim")
    if d.get("fast_mode"):
        plain += " ⚡"
        styled += paint(" ⚡", "warn")
    if (d.get("thinking") or {}).get("enabled"):
        plain += " 🧠"
        styled += paint(" 🧠", "dim")
    segs.append(Seg(styled, plain, 100))

    agent = (d.get("agent") or {}).get("name")
    if agent:
        segs.append(Seg(paint("@" + agent, "agent"), "@" + agent, 70))

    ws = d.get("workspace") or {}
    path = short_path(d.get("cwd") or ws.get("current_dir"), ws.get("project_dir"),
                      (ws.get("repo") or {}).get("name"))
    segs.append(Seg(paint("📁 " + path, "dir"), "📁 " + path, 95))

    added = len(ws.get("added_dirs") or [])
    if added:
        txt = "+%dd" % added
        segs.append(Seg(paint(txt, "dim"), txt, 20))

    tool = toolchain(d.get("cwd") or ws.get("current_dir"))
    if tool:
        segs.append(Seg(paint(tool, "dim"), tool, 30))

    git = git_info(d.get("cwd") or ws.get("current_dir"))
    if git.get("repo"):
        branch = git.get("branch") or "?"
        plain = "🌿 " + branch
        styled = paint("🌿 " + branch, "branch")
        flags = (
            (git.get("staged"), "+%d", "staged"),
            (git.get("dirty"), "~%d", "dirty"),
            (git.get("untracked"), "?%d", "untracked"),
            (git.get("conflict"), "!%d", "conflict"),
            (git.get("stash"), "*%d", "dim"),
        )
        for count, tmpl, key in flags:
            if count:
                txt = " " + tmpl % count
                plain += txt
                styled += paint(txt, key)
        for count, arrow in ((git.get("ahead"), "↑"), (git.get("behind"), "↓")):
            if count:
                txt = " %s%d" % (arrow, count)
                plain += txt
                styled += paint(txt, "ahead")
        segs.append(Seg(styled, plain, 90))

    if ws.get("git_worktree"):
        txt = "🔀 " + str(ws["git_worktree"])
        segs.append(Seg(paint(txt, "warn"), txt, 60))

    cost = d.get("cost") or {}
    la, lr = int(cost.get("total_lines_added") or 0), int(cost.get("total_lines_removed") or 0)
    if la or lr:
        plain = "+%d -%d" % (la, lr)
        styled = paint("+%d" % la, "added") + " " + paint("-%d" % lr, "removed")
        segs.append(Seg(styled, plain, 50))

    pr = d.get("pr") or {}
    if pr.get("number"):
        txt = "PR #%s" % pr["number"]
        segs.append(Seg(paint(txt, "pr"), txt, 65))

    vim = (d.get("vim") or {}).get("mode")
    if vim:
        segs.append(Seg(paint(vim, "vim", bold=True), vim, 80))

    style = (d.get("output_style") or {}).get("name")
    if style and style != "default":
        segs.append(Seg(paint(style, "dim"), style, 25))

    return segs


def build_budget(d):
    """Line 2: budget/time -- context, cache, rate limits, cost, duration."""
    segs = []
    ctx = d.get("context_window") or {}
    size = int(ctx.get("context_window_size") or 200000)
    used_in = int(ctx.get("total_input_tokens") or 0)
    pct = ctx.get("used_percentage")
    if pct is None:
        pct = (used_in / float(size) * 100.0) if size else 0.0
    pct = float(pct)
    key = heat(pct)
    label = " %d%% %s/%s" % (int(pct), fmt_tokens(used_in), fmt_tokens(size))
    plain = "[" + "█" * CFG["bar_width"] + "]" + label
    styled = (paint("[", "dim") + bar(pct, CFG["bar_width"], key) +
              paint("]", "dim") + paint(label, key, bold=pct >= 90))
    segs.append(Seg(styled, plain, 100))

    usage = ctx.get("current_usage") or {}
    reads = int(usage.get("cache_read_input_tokens") or 0)
    fresh = int(usage.get("input_tokens") or 0)
    writes = int(usage.get("cache_creation_input_tokens") or 0)
    denom = reads + fresh + writes
    if denom:
        hit = reads * 100.0 / denom
        txt = "cache %d%%" % int(hit)
        segs.append(Seg(paint(txt, "ok" if hit >= 70 else "dim"), txt, 30))

    now = time.time()
    for field, name, prio in (("five_hour", "5h", 85), ("seven_day", "7d", 75)):
        rl = (d.get("rate_limits") or {}).get(field) or {}
        rp = rl.get("used_percentage")
        if rp is None:
            continue
        rp = float(rp)
        plain = "%s %d%%" % (name, int(rp))
        styled = paint(plain, heat(rp), bold=rp >= 90)
        resets = rl.get("resets_at")
        if resets:
            left = " ↻" + fmt_dur(float(resets) - now)
            plain += left
            styled += paint(left, "dim")
        segs.append(Seg(styled, plain, prio))

    cost = d.get("cost") or {}
    session_cost = float(cost.get("total_cost_usd") or 0.0)
    money_plain = fmt_cost(session_cost)
    money_styled = paint(money_plain, "cost")
    total = daily_cost(d.get("session_id"), session_cost)
    if total is not None and total > session_cost + 1e-9:
        extra = " · %s/d" % fmt_cost(total)
        money_plain += extra
        money_styled += paint(extra, "daily")
    segs.append(Seg(money_styled, money_plain, 70))

    dur_ms = float(cost.get("total_duration_ms") or 0.0)
    api_ms = float(cost.get("total_api_duration_ms") or 0.0)
    if dur_ms > 0:
        plain = "up " + fmt_dur(dur_ms / 1000.0)
        styled = paint(plain, "time")
        if api_ms > 0:
            extra = " (api %s)" % fmt_dur(api_ms / 1000.0)
            plain += extra
            styled += paint(extra, "dim")
        segs.append(Seg(styled, plain, 40))

    name = d.get("session_name")
    if name:
        txt = name if len(name) <= 24 else name[:23] + "…"
        segs.append(Seg(paint(txt, "dim"), txt, 20))

    ver = d.get("version")
    if ver:
        txt = "cc " + ver
        segs.append(Seg(paint(txt, "dim"), txt, 10))

    if CFG["show_clock"]:
        txt = time.strftime("%H:%M")
        segs.append(Seg(paint(txt, "dim"), txt, 35))

    return segs


# ------------------------------------------------------------------- main -----

DEMO_GIT = {
    "repo": True, "branch": "main", "staged": 2, "dirty": 3, "untracked": 1,
    "conflict": 0, "stash": 2, "ahead": 1, "behind": 0,
}

DEMO = {
    "cwd": "/demo/app/src/api",
    "session_id": "demo-session",
    "model": {"id": "claude-opus-5", "display_name": "Opus 5"},
    "workspace": {"current_dir": "/demo/app/src/api", "project_dir": "/demo/app",
                  "added_dirs": [], "repo": {"host": "github.com", "owner": "me", "name": "app"}},
    "version": "2.1.224",
    "output_style": {"name": "default"},
    "cost": {"total_cost_usd": 0.4231, "total_duration_ms": 742000,
             "total_api_duration_ms": 96000, "total_lines_added": 156,
             "total_lines_removed": 23},
    "context_window": {"total_input_tokens": 96000, "total_output_tokens": 1200,
                       "context_window_size": 200000, "used_percentage": 48,
                       "remaining_percentage": 52,
                       "current_usage": {"input_tokens": 4200, "output_tokens": 1200,
                                         "cache_creation_input_tokens": 5000,
                                         "cache_read_input_tokens": 86800}},
    "fast_mode": True,
    "effort": {"level": "high"},
    "thinking": {"enabled": True},
    "rate_limits": {"five_hour": {"used_percentage": 24.0, "resets_at": time.time() + 6120},
                    "seven_day": {"used_percentage": 41.0}},
    "pr": {"number": 42},
}


def columns():
    for var in ("COLUMNS",):
        try:
            n = int(os.environ.get(var) or 0)
            if n > 20:
                return n
        except ValueError:
            pass
    return 120


def main():
    if "--demo" in sys.argv:
        global GIT_OVERRIDE, DEMO_MODE
        GIT_OVERRIDE, DEMO_MODE = DEMO_GIT, True
        data = DEMO
    else:
        try:
            raw = sys.stdin.read()
            data = json.loads(raw) if raw.strip() else {}
        except (ValueError, OSError):
            data = {}
    if not isinstance(data, dict):
        data = {}

    width = columns()
    identity = build_identity(data)
    budget = build_budget(data)

    if CFG["two_lines"]:
        lines = [fit(identity, width), fit(budget, width)]
    else:
        lines = [fit(identity + budget, width)]
    sys.stdout.write("\n".join(l for l in lines if l))
    sys.stdout.write("\n")


if __name__ == "__main__":
    try:
        main()
    except Exception:  # never break the UI over a status line
        try:
            cwd = os.path.basename(os.getcwd()) or "/"
        except OSError:
            cwd = "?"
        sys.stdout.write("◆ claude │ 📁 %s\n" % cwd)
