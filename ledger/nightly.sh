#!/bin/sh
# nightly.sh on       a checked copy every night, kept in your Library folder on this Mac
# nightly.sh off      stops it and keeps the copies
# nightly.sh now      makes one at once
# macOS starts this every half hour. It does its work once a day, at the first chance after two in the morning, so a Mac
# that was asleep or had Docker closed still gets its copy. The scripts are copied out of this folder because macOS
# does not let background work read the Desktop.
home="$HOME/Library/Application Support/tabbyTally" label=local.tabbytally.nightly
agent="$HOME/Library/LaunchAgents/$label.plist" copies="$home/backups"
PATH=/usr/local/bin:/opt/homebrew/bin:$HOME/.docker/bin:/usr/bin:/bin:/usr/sbin:/sbin; export PATH
umask 077

save() {
  sh "$home/backup.sh" "$copies"
  result=$?
  # A copy that fails its check is not made again and again. The app says so on its first page.
  [ $result -eq 1 ] || date +%Y-%m-%d > "$home/last"
  [ $result -eq 0 ] && tidy
  return $result
}
# Keeps the newest 14, and the first of each of the last 12 months.
tidy() {
  cd "$copies" || return
  ls | grep -E '^ledger-[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{4}\.dump$' | sort > "$home/all"
  { tail -14 "$home/all"; awk '{ m = substr($0, 8, 7); if (m != last) print; last = m }' "$home/all" | tail -12; } | sort -u > "$home/keep"
  comm -23 "$home/all" "$home/keep" | while read -r old; do rm -f "./$old"; done
  rm -f "$home/all" "$home/keep"
}

case $1 in
  on)
    mkdir -p "$copies" "$HOME/Library/LaunchAgents" && chmod 700 "$home" "$copies" || exit 1
    here=$(cd "$(dirname "$0")" && pwd)
    cp "$here/backup.sh" "$here/nightly.sh" "$home/" || exit 1
    cat > "$agent" << END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$label</string>
<key>ProgramArguments</key><array><string>/bin/sh</string><string>$home/nightly.sh</string><string>run</string></array>
<key>StartInterval</key><integer>1800</integer>
<key>RunAtLoad</key><true/>
<key>ProcessType</key><string>Background</string>
<key>StandardOutPath</key><string>$home/nightly.log</string>
<key>StandardErrorPath</key><string>$home/nightly.log</string>
</dict></plist>
END
    launchctl bootout "gui/$(id -u)/$label" 2> /dev/null
    launchctl bootstrap "gui/$(id -u)" "$agent" || { echo 'macOS did not accept the nightly job.'; exit 1; }
    echo "Nightly copies are on. They are kept in $copies" ;;
  off)
    launchctl bootout "gui/$(id -u)/$label" 2> /dev/null
    rm -f "$agent"
    echo "Nightly copies are off. Those already made stay in $copies" ;;
  now) [ -d "$copies" ] || { echo 'Turn nightly copies on first: nightly.sh on'; exit 1; }; save ;;
  run)
    [ "$(date +%H)" -ge 2 ] && [ "$(cat "$home/last" 2> /dev/null)" != "$(date +%Y-%m-%d)" ] || exit 0
    docker info > /dev/null 2>&1 || exit 0
    date; save ;;
  *) echo 'Use: nightly.sh on, off or now'; exit 1 ;;
esac
