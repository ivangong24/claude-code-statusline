#!/usr/bin/env bash
#
# Installer for claude-code-statusline.
#
#   curl -fsSL https://raw.githubusercontent.com/ivangong24/claude-code-statusline/main/install.sh | bash
#
# Copies statusline.py into ~/.claude/ and registers it in ~/.claude/settings.json,
# backing up any existing settings first. Re-running is safe.

set -euo pipefail

REPO_RAW="https://raw.githubusercontent.com/ivangong24/claude-code-statusline/main"
CLAUDE_DIR="${CLAUDE_DIR:-$HOME/.claude}"
MODE="install"
LINK=0
KEEP_SETTINGS=0

bold=""; dim=""; red=""; green=""; reset=""
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  bold=$'\033[1m'; dim=$'\033[2m'; red=$'\033[31m'; green=$'\033[32m'; reset=$'\033[0m'
fi

say()  { printf '%s\n' "$*"; }
ok()   { printf '%s✓%s %s\n' "$green" "$reset" "$*"; }
warn() { printf '%s!%s %s\n' "$red" "$reset" "$*" >&2; }
die()  { printf '%serror:%s %s\n' "$red" "$reset" "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
Usage: install.sh [options]

  --link             symlink statusline.py instead of copying (for development)
  --keep-settings    install the script but do not touch settings.json
  --uninstall        remove the status line and its settings entry
  -h, --help         show this help

Environment:
  CLAUDE_DIR         Claude Code config dir (default: ~/.claude)
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --link)          LINK=1 ;;
    --keep-settings) KEEP_SETTINGS=1 ;;
    --uninstall)     MODE="uninstall" ;;
    -h|--help)       usage; exit 0 ;;
    *) usage >&2; die "unknown option: $1" ;;
  esac
  shift
done

PY="$(command -v python3 || true)"
[ -n "$PY" ] || die "python3 is required but was not found in PATH"

DEST="$CLAUDE_DIR/statusline.py"
SETTINGS="$CLAUDE_DIR/settings.json"

# The command written into settings.json: keep it tilde-based for the default
# location so the file stays portable between machines.
if [ "$CLAUDE_DIR" = "$HOME/.claude" ]; then
  SL_CMD="~/.claude/statusline.py"
else
  SL_CMD="$DEST"
fi

# ------------------------------------------------------------------ uninstall
if [ "$MODE" = "uninstall" ]; then
  if [ -f "$SETTINGS" ] && [ "$KEEP_SETTINGS" -eq 0 ]; then
    CLAUDE_SETTINGS="$SETTINGS" "$PY" <<'PYEOF'
import json, os, shutil, sys, time
path = os.environ["CLAUDE_SETTINGS"]
try:
    with open(path) as fh:
        data = json.load(fh)
except (OSError, ValueError):
    sys.exit(0)
if isinstance(data, dict) and "statusLine" in data:
    shutil.copy2(path, path + ".backup-" + time.strftime("%Y%m%d-%H%M%S"))
    del data["statusLine"]
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)
    print("removed statusLine from settings.json")
PYEOF
  fi
  rm -f "$DEST"
  ok "uninstalled"
  say "${dim}Daily-cost ledger left at $CLAUDE_DIR/statusline-state.json (delete it if you want).${reset}"
  exit 0
fi

# --------------------------------------------------------------------- source
# Prefer a statusline.py sitting next to this installer (git clone), otherwise
# download it. The marker check avoids picking up an unrelated file when the
# installer is piped from curl and $0 resolves to the current directory.
SRC=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
  candidate="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/statusline.py"
  if [ -f "$candidate" ] && grep -q "Claude Code status line" "$candidate" 2>/dev/null; then
    SRC="$candidate"
  fi
fi

TMPDIR_SELF=""
if [ -z "$SRC" ]; then
  command -v curl >/dev/null 2>&1 || die "curl is required to download statusline.py"
  TMPDIR_SELF="$(mktemp -d)"
  trap 'rm -rf "$TMPDIR_SELF"' EXIT
  say "${dim}downloading statusline.py…${reset}"
  curl -fsSL "$REPO_RAW/statusline.py" -o "$TMPDIR_SELF/statusline.py" \
    || die "download failed: $REPO_RAW/statusline.py"
  grep -q "Claude Code status line" "$TMPDIR_SELF/statusline.py" \
    || die "downloaded file does not look like statusline.py"
  SRC="$TMPDIR_SELF/statusline.py"
  LINK=0
fi

# -------------------------------------------------------------------- install
mkdir -p "$CLAUDE_DIR"
rm -f "$DEST"
if [ "$LINK" -eq 1 ]; then
  ln -s "$SRC" "$DEST"
  ok "linked $DEST -> $SRC"
else
  cp "$SRC" "$DEST"
  chmod +x "$DEST"
  ok "installed $DEST"
fi

if [ "$KEEP_SETTINGS" -eq 0 ]; then
  CLAUDE_SETTINGS="$SETTINGS" SL_CMD="$SL_CMD" "$PY" <<'PYEOF'
import json, os, shutil, sys, time

path = os.environ["CLAUDE_SETTINGS"]
cmd = os.environ["SL_CMD"]
data = {}

if os.path.exists(path):
    with open(path) as fh:
        text = fh.read().strip()
    if text:
        try:
            data = json.loads(text)
        except ValueError:
            sys.exit("settings.json is not valid JSON -- fix or move it, then re-run")
        if not isinstance(data, dict):
            sys.exit("settings.json does not contain a JSON object")
    backup = path + ".backup-" + time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(path, backup)
    print("backed up settings to " + os.path.basename(backup))

old = data.get("statusLine")
if isinstance(old, dict) and old.get("command") not in (None, cmd):
    print("replacing existing statusLine command: %s" % old.get("command"))

data["statusLine"] = {
    "type": "command",
    "command": cmd,
    "padding": 0,
    "refreshInterval": 10,
}
tmp = "%s.%d.tmp" % (path, os.getpid())
with open(tmp, "w") as fh:
    json.dump(data, fh, indent=2)
    fh.write("\n")
os.replace(tmp, path)
print("registered statusLine in settings.json")
PYEOF
else
  say "${dim}skipped settings.json; add this yourself:${reset}"
  say "  \"statusLine\": { \"type\": \"command\", \"command\": \"$SL_CMD\", \"refreshInterval\": 10 }"
fi

# --------------------------------------------------------------------- verify
say ""
if out="$("$PY" "$DEST" --demo 2>&1)"; then
  say "${bold}Preview:${reset}"
  printf '%s\n' "$out"
else
  warn "the script did not run cleanly:"
  printf '%s\n' "$out" >&2
  exit 1
fi

say ""
ok "done -- open a new Claude Code session (or run /statusline) to see it"
