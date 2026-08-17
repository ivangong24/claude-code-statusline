# claude-code-statusline

A fast, dependency-free status line for [Claude Code](https://code.claude.com/docs) that shows what you actually need while working: how much **context window** is left, what **git** is doing, and what you're **spending** — on one or two compact, colour-coded lines.

<img src="docs/preview.svg" alt="Status line showing model, path, git state, context window gauge, rate limits and cost" width="100%">

```
◆ Opus 5 ·high ⚡ 🧠 │ 📁 app/src/api │ 🐍 3.12.1 │ 🌿 main +2 ~3 ?1 *2 ↑1 │ +156 -23 │ PR #42
[██████░░░░░░] 48% 96k/200k │ cache 90% │ 5h 24% ↻1h41m │ 7d 41% │ $0.42 · $2.45/d │ up 12m (api 1m) │ 09:25
```

Pure Python 3 standard library. No `jq`, no `ccusage`, no Node, no network calls. Roughly **30 ms** per render.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/ivangong24/claude-code-statusline/main/install.sh | bash
```

That copies `statusline.py` to `~/.claude/statusline.py`, registers it in `~/.claude/settings.json` (backing up any existing file first), and prints a preview. Restart Claude Code — or run `/statusline` — to see it.

<details>
<summary>Other ways to install</summary>

**From a clone** (use `--link` so edits to your clone take effect immediately):

```bash
git clone https://github.com/ivangong24/claude-code-statusline.git
cd claude-code-statusline
./install.sh --link
```

**Manual.** Copy `statusline.py` to `~/.claude/statusline.py`, `chmod +x` it, and add to `~/.claude/settings.json`:

```json
{
  "statusLine": {
    "type": "command",
    "command": "~/.claude/statusline.py",
    "padding": 0,
    "refreshInterval": 10
  }
}
```

**Options.** `--keep-settings` installs the script without touching `settings.json`; `CLAUDE_DIR=/path ./install.sh` targets a non-default config dir.

</details>

**Uninstall:** `./install.sh --uninstall`, or `curl -fsSL .../install.sh | bash -s -- --uninstall`.

## Requirements

- Claude Code **2.1.x** (developed against 2.1.224; older versions simply show fewer segments)
- **Python 3.6+** — the system `python3` on macOS and most Linux distros is fine
- `git` is optional; without a repo the git segments disappear

## What it shows

**Line 1 — where you are**

| Segment | Meaning |
|---|---|
| `◆ Opus 5 ·high` | Model, with the live reasoning effort (`/effort` changes show up immediately) |
| `⚡` `🧠` | Fast mode on / extended thinking on |
| `📁 app/…/src` | Path anchored on the project root rather than a deep absolute path |
| `🐍 3.12.1` | Toolchain: active virtualenv or conda env, `.python-version`, `.nvmrc`, R (`renv.lock`/`DESCRIPTION`), Rust, Go, Node |
| `🌿 main` | Branch, or `@a1b2c3d` when HEAD is detached |
| `+2 ~3 ?1 !1 *2` | Staged, modified, untracked, conflicted, stashed |
| `↑1 ↓2` | Commits ahead of / behind upstream |
| `🔀 feature-x` | Git worktree, when you're in one |
| `+156 -23` | Lines added/removed this session |
| `PR #42` | Open pull request for the branch |
| `NORMAL` | Vim mode, when vim bindings are on |

**Line 2 — what you're spending**

| Segment | Meaning |
|---|---|
| `[██████░░░░░░] 48% 96k/200k` | Context window used. Green → yellow → orange → **bold red** as it fills |
| `cache 90%` | Prompt-cache hit rate for the last API call — high is cheap and fast |
| `5h 24% ↻1h41m` | Rate limit consumed and time to reset (Pro/Max subscribers) |
| `7d 41%` | Weekly rate limit |
| `$0.42 · $2.46/d` | This session's estimated cost, and today's total across **all** sessions |
| `up 12m (api 1m)` | Wall-clock session time, and time actually spent waiting on the API |
| `14:32` | Clock |

Segments only appear when the underlying data exists, so early in a session the line is short and grows as Claude Code fills in context, cost and rate-limit data.

## Design notes

The status line runs on every UI event (Claude Code debounces at 300 ms), so cost per render matters:

- **One git call.** A single `git status --porcelain=v2 --branch` yields branch, upstream divergence and all file states together; results are cached for 1.5 s in `$TMPDIR`. Stash count comes from reading `.git/logs/refs/stash` rather than spawning `git stash list`.
- **No subprocesses for toolchain detection.** Marker files are read directly and cached for 30 s — unlike status lines that shell out to `python --version` on every keystroke.
- **Daily cost without external tools.** Claude Code reports only the *current* session's cost, so a small ledger at `~/.claude/statusline-state.json` keys spend by session id and sums today's. That survives `/clear` (which resets session cost to `$0`) and adds up concurrent sessions. About a week of history is kept.
- **Width-aware.** Every segment carries a drop priority and the line is trimmed to fit `$COLUMNS`, so a narrow pane loses the clock and version — never the model or the context gauge.
- **Fails quietly.** Empty or malformed stdin, `null` fields early in a session, missing `rate_limits`, non-git and nonexistent directories all render fine; a catch-all prints a minimal line rather than breaking your UI.

## Privacy

The status line makes **no network calls** and sends **no telemetry**. It runs one `git` command (as an argument list, never through a shell) and reads local files. The only thing it writes outside its cache is `~/.claude/statusline-state.json`, a local ledger of session id → cost used for the daily total; delete it any time. Everything it displays comes from the JSON Claude Code hands it on stdin.

## Configuration

Edit the `CFG` dict at the top of `statusline.py`:

| Key | Default | Effect |
|---|---|---|
| `two_lines` | `True` | Set `False` for a single line (segments drop sooner) |
| `show_toolchain` | `True` | Python/Node/R/Rust/Go hint |
| `show_clock` | `True` | Trailing clock |
| `show_daily_cost` | `True` | The `· $2.46/d` ledger total |
| `bar_width` | `12` | Context gauge width in cells |
| `git_ttl` | `1.5` | Seconds to cache git state |
| `toolchain_ttl` | `30.0` | Seconds to cache toolchain detection |
| `separator` | `" │ "` | Segment separator |
| `max_path_parts` | `3` | Trailing path components before eliding |

Colours live in the `FG` dict as 256-colour codes. `NO_COLOR=1` disables colour entirely.

Preview changes without waiting for a real event:

```bash
python3 ~/.claude/statusline.py --demo
COLUMNS=80 python3 ~/.claude/statusline.py --demo   # test narrow terminals
```

The README preview image is generated from the real output, so it can't drift:

```bash
python3 docs/make_preview.py   # rewrites docs/preview.svg
```

## Troubleshooting

**Nothing appears.** Confirm `statusLine` is in `~/.claude/settings.json` and that `~/.claude/statusline.py` is executable, then start a new session. `python3 ~/.claude/statusline.py --demo` should print two lines.

**Boxes or misaligned glyphs.** Your terminal font lacks the block/emoji glyphs. Swap `separator` for `" | "` and edit the emoji in `build_identity`.

**Colours look wrong.** The palette targets 256-colour terminals on a dark background. Adjust `FG`, or set `NO_COLOR=1`.

**No `5h`/`7d` segments.** Rate-limit data is only sent to Claude.ai Pro/Max subscribers, and only after the first API response in a session.

**Daily cost looks low.** Cost is Claude Code's own client-side estimate, and the ledger only counts sessions that ran *after* installing. It's a trend indicator, not a bill.

## Credits

Inspired by Andrea Grandi's [Claude Code status line script](https://www.andreagrandi.it/posts/claude-code-status-line-script/), rebuilt around the richer JSON that current Claude Code versions provide (context window, rate limits, effort level, PR state) and with the external `ccusage` dependency replaced by a local ledger.

Field reference: [Claude Code status line docs](https://code.claude.com/docs/en/statusline).

## License

MIT — see [LICENSE](LICENSE).
