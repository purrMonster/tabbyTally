#!/bin/sh
# Saves everything the app has recorded into a folder of your choice: backup.sh /path/to/folder
# The file holds private data. Mailbox passwords in it are sealed; their key stays in Docker, so after a full
# restore on another computer the mailbox passwords are typed in again.
[ -d "$1" ] || { echo 'Give the folder to save into.'; exit 1; }
file=$(cd "$1" && pwd)/ledger-$(date +%Y-%m-%d-%H%M).dump
cd "$(dirname "$0")" || exit 1
umask 077
docker compose exec -T postgres pg_dump -U postgres -Fc tabbytally > "$file.part" && [ -s "$file.part" ] && mv "$file.part" "$file" && echo "Saved $file" \
  || { rm -f "$file.part"; echo 'The backup failed. Is the app running?'; exit 1; }
