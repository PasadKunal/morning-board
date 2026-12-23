#!/bin/bash
# Asks GitHub to update the page every 15 minutes while this Mac is on and awake.
#   Set up:   bash -c "$(curl -fsSL https://raw.githubusercontent.com/PasadKunal/morning-board/main/mac-timer.sh)"
#   Remove:   bash ~/MorningBoard/remove.sh
set -euo pipefail
REPO="PasadKunal/morning-board"; DIR="$HOME/MorningBoard"; LABEL="com.morningboard.timer"; PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
[ "$(uname)" = Darwin ] || { echo "This setup is for macOS."; exit 1; }
mkdir -p "$DIR" "$HOME/Library/LaunchAgents"

GH="$(command -v gh || true)"; [ -n "$GH" ] || GH="$DIR/gh"
if [ ! -x "$GH" ]; then
  echo "Downloading GitHub's official command line tool..."
  tag="$(curl -fsSLI -o /dev/null -w '%{url_effective}' https://github.com/cli/cli/releases/latest)"; v="${tag##*/v}"
  case "$(uname -m)" in arm64) a=arm64;; *) a=amd64;; esac
  f="gh_${v}_macOS_$a.zip"; t="$(mktemp -d)"; u="https://github.com/cli/cli/releases/download/v$v"
  curl -fsSL -o "$t/$f" "$u/$f"; curl -fsSL -o "$t/sums" "$u/gh_${v}_checksums.txt"
  (cd "$t" && grep " $f\$" sums | shasum -a 256 -c - >/dev/null) || { echo "The download did not match its checksum. Nothing was installed."; exit 1; }
  unzip -q "$t/$f" -d "$t"; cp "$t/gh_${v}_macOS_$a/bin/gh" "$GH"; chmod +x "$GH"; rm -rf "$t"
fi

if ! "$GH" auth status --hostname github.com >/dev/null 2>&1; then
  echo "Sign in to GitHub: copy the code shown below, press Return, and approve it in your browser."
  "$GH" auth login --hostname github.com --git-protocol https --skip-ssh-key --web
fi
[ "$("$GH" api "repos/$REPO" --jq .permissions.push)" = true ] || { echo "This GitHub account cannot update $REPO. Sign in as its owner with: $GH auth login"; exit 1; }

cat > "$DIR/update.sh" <<INNER
#!/bin/bash
# Started by macOS every 5 minutes, and right after waking. Asks for an update when the last one began 14 or more minutes ago.
GH="$GH"; REPO="$REPO"
say() { echo "\$(date '+%m-%d %H:%M') \$*"; }
[ "\$(wc -c < "$DIR/log.txt" 2>/dev/null || echo 0)" -gt 200000 ] && : > "$DIR/log.txt"
for n in 1 2 3 4; do      # the network can take a moment after waking
  if last=\$("\$GH" api "repos/\$REPO/actions/runs?per_page=1" --jq '.workflow_runs[0] | if . == null then "0 none" else "\(.created_at | fromdateiso8601) \(.status)" end' 2>&1); then
    set -- \$last
    if [ "\$2" != completed ] && [ "\$2" != none ]; then say "an update is already running"; exit 0; fi
    if [ \$(( \$(date +%s) - \$1 )) -lt 840 ]; then say "updated recently"; exit 0; fi
    if out=\$("\$GH" api -X POST "repos/\$REPO/actions/workflows/update.yml/dispatches" -f ref=main 2>&1); then say "update started"; exit 0; fi
    last="\$out"
  fi
  sleep 20
done
say "could not reach GitHub: \$last"
INNER
cat > "$DIR/remove.sh" <<INNER
#!/bin/bash
launchctl bootout "gui/\$(id -u)/$LABEL" 2>/dev/null
rm -f "$PLIST"
echo "The timer is off. You can delete the $DIR folder."
INNER
chmod +x "$DIR/update.sh" "$DIR/remove.sh"
cat > "$PLIST" <<XML
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$LABEL</string>
<key>ProgramArguments</key><array><string>/bin/bash</string><string>$DIR/update.sh</string></array>
<key>RunAtLoad</key><true/>
<key>StartCalendarInterval</key><array>
<dict><key>Minute</key><integer>0</integer></dict>
<dict><key>Minute</key><integer>5</integer></dict>
<dict><key>Minute</key><integer>10</integer></dict>
<dict><key>Minute</key><integer>15</integer></dict>
<dict><key>Minute</key><integer>20</integer></dict>
<dict><key>Minute</key><integer>25</integer></dict>
<dict><key>Minute</key><integer>30</integer></dict>
<dict><key>Minute</key><integer>35</integer></dict>
<dict><key>Minute</key><integer>40</integer></dict>
<dict><key>Minute</key><integer>45</integer></dict>
<dict><key>Minute</key><integer>50</integer></dict>
<dict><key>Minute</key><integer>55</integer></dict>
</array>
<key>StandardOutPath</key><string>$DIR/log.txt</string><key>StandardErrorPath</key><string>$DIR/log.txt</string>
</dict></plist>
XML
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true; sleep 1
: > "$DIR/log.txt"
launchctl bootstrap "gui/$(id -u)" "$PLIST"
for _ in $(seq 45); do [ -s "$DIR/log.txt" ] && break; sleep 2; done
echo; echo "First check: $(cat "$DIR/log.txt")"
grep -qE "update started|updated recently|already running" "$DIR/log.txt" || { echo "That did not work. Send the line above to Claude."; exit 1; }
echo "Done. The page now updates every 15 minutes while this Mac is on and awake."
