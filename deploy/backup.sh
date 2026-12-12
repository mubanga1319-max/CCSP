#!/usr/bin/env bash
# Nightly database backup, kept for 14 days. Copy the folder off the server
# too (for example to the Synology NAS).
# Cron (as root):  15 2 * * * bash /opt/ccsp/deploy/backup.sh >/dev/null
set -euo pipefail
DEST=/var/backups/ccsp
DB=$(grep -E '^CCSP_DB_NAME=' /etc/ccsp/ccsp.env | cut -d= -f2)
install -d -m 700 "$DEST"
FILE="$DEST/ccsp-$(date +%Y%m%d-%H%M%S).sql.gz"
sudo -u postgres pg_dump --no-owner "${DB:-ccsp}" | gzip > "$FILE"
chmod 600 "$FILE"
find "$DEST" -name 'ccsp-*.sql.gz' -mtime +14 -delete
echo "    Backup: $FILE"
