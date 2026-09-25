#!/usr/bin/env bash
# Install (or reinstall) the launchd jobs that drive the health digest locally.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PLIST_SRC="$SCRIPT_DIR/launchd"
PLIST_DST="$HOME/Library/LaunchAgents"
UID_NUM="$(id -u)"

JOBS=(
    com.example.health-digest.morning
    com.example.health-digest.evening
    com.example.health-digest.weekly
)

mkdir -p "$PLIST_DST"
mkdir -p "$HOME/Library/Logs/health-digest"

chmod +x "$SCRIPT_DIR/health_digest.sh"

for job in "${JOBS[@]}"; do
    src="$PLIST_SRC/$job.plist"
    dst="$PLIST_DST/$job.plist"

    if [[ ! -f "$src" ]]; then
        echo "ERROR: missing $src" >&2
        exit 1
    fi

    # Unload first so a re-run picks up any plist changes.
    launchctl bootout "gui/$UID_NUM/$job" 2>/dev/null || true
    # Plists ship with __PROJECT_DIR__/__HOME__ placeholders; fill them in for this machine.
    sed -e "s#__PROJECT_DIR__#$PROJECT_DIR#g" -e "s#__HOME__#$HOME#g" "$src" > "$dst"
    launchctl bootstrap "gui/$UID_NUM" "$dst"
    echo "Loaded $job"
done

echo ""
echo "Done. Useful commands:"
echo "  Trigger now (smoke test):"
echo "    launchctl kickstart -k gui/$UID_NUM/com.example.health-digest.morning"
echo "  Inspect next scheduled fire time:"
echo "    launchctl print gui/$UID_NUM/com.example.health-digest.morning | grep -i next"
echo "  Watch logs:"
echo "    tail -f ~/Library/Logs/health-digest/morning.log"
echo "  Uninstall:"
echo "    launchctl bootout gui/$UID_NUM/com.example.health-digest.morning"
