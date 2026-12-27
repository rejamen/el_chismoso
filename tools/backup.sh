#!/usr/bin/env bash
# Backs up letters/ (and rules/personal.md) to an S3 bucket.
#
# letters/ is mirrored: a letter you delete here disappears from the backup too. The safety net
# is the bucket's versioning: deleted and overwritten versions are kept until the bucket's
# lifecycle rule removes them (30 days recommended).
#
# Config: backup.env in the repo root (see backup.env.example), or the file named by
# CHISMOSO_BACKUP_CONFIG. Usage:  tools/backup.sh [--force]
#   --force   skip the safety checks (empty folder, too many deletions)
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATUS_FILE="${BACKUP_STATUS_FILE:-$DIR/backup-status.json}"
STATUS_DONE=0

# Leaves the result of this run in backup-status.json; the web page reads it to warn you.
# write_status ok|fail <reason> <detail> [bytes objects]  (size is kept from the last good run when not given)
write_status() {
  STATUS_DONE=1
  python3 -I - "$STATUS_FILE" "$1" "$2" "$3" "${4:-}" "${5:-}" <<'PY' || true
import datetime, json, os, sys
path, result, reason, detail, size, objects = sys.argv[1:7]
now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
try:
    with open(path, encoding="utf-8") as f:
        old = json.load(f)
except (OSError, ValueError):
    old = {}
last_ok = now if result == "ok" else old.get("last_ok")
bytes_, objects_ = old.get("bytes"), old.get("objects")
if size.isdigit() and objects.isdigit():
    bytes_, objects_ = int(size), int(objects)
data = {"ok": result == "ok", "at": now, "last_ok": last_ok, "reason": reason, "detail": detail,
        "bytes": bytes_, "objects": objects_}
with open(path + ".tmp", "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
os.replace(path + ".tmp", path)
PY
}
# Any unexpected failure (no internet, bad credentials, aws error) ends here
trap 'rc=$?; if [ "$rc" -ne 0 ] && [ "$STATUS_DONE" -eq 0 ]; then write_status fail error "backup.sh exited with code $rc"; fi' EXIT

CONFIG="${CHISMOSO_BACKUP_CONFIG:-$DIR/backup.env}"
FORCE=0
[ "${1:-}" = "--force" ] && FORCE=1

[ -f "$CONFIG" ] || { echo "No config file at $CONFIG (copy backup.env.example to backup.env)." >&2; exit 2; }
# shellcheck source=/dev/null
. "$CONFIG"
STATUS_FILE="${BACKUP_STATUS_FILE:-$STATUS_FILE}"
: "${BACKUP_BUCKET:?BACKUP_BUCKET is not set in $CONFIG}"
PROFILE="${BACKUP_PROFILE:-chismoso}"
REGION="${BACKUP_REGION:-}"
PREFIX="${BACKUP_PREFIX:-}"; [ -z "$PREFIX" ] || PREFIX="${PREFIX%/}/"
LETTERS="${BACKUP_LETTERS:-$DIR/letters}"
MAX_DELETE_PERCENT="${BACKUP_MAX_DELETE_PERCENT:-50}"

# systemd does not have /snap/bin in its PATH
AWS="$(command -v aws || true)"
[ -n "$AWS" ] || AWS=/snap/bin/aws
[ -x "$AWS" ] || { echo "aws cli not found." >&2; exit 2; }
aws_cmd() { "$AWS" --profile "$PROFILE" ${REGION:+--region "$REGION"} "$@"; }

DEST="s3://$BACKUP_BUCKET/${PREFIX}letters"
log() { echo "[$(date '+%F %T')] $*"; }

# Safety 1: never mirror an empty or missing folder (unmounted disk, wrong path, fresh install)
if [ "$FORCE" -eq 0 ]; then
  [ -d "$LETTERS" ] || { log "ABORTED: $LETTERS does not exist."; write_status fail missing_folder "$LETTERS does not exist"; exit 3; }
  [ -n "$(ls -A "$LETTERS")" ] || { log "ABORTED: $LETTERS is empty (use --force if that is really what you want)."; write_status fail empty_folder "$LETTERS is empty"; exit 3; }
fi

# Safety 2: dry run first; refuse if the sync would wipe out a big part of the backup
to_delete=$(aws_cmd s3 sync "$LETTERS" "$DEST" --delete --exclude '*.tmp' --dryrun | grep -c '(dryrun) delete:' || true)
in_backup=$({ aws_cmd s3 ls "$DEST/" --recursive || true; } | wc -l)
if [ "$FORCE" -eq 0 ] && [ "$to_delete" -gt 10 ] && [ $((to_delete * 100)) -gt $((in_backup * MAX_DELETE_PERCENT)) ]; then
  log "ABORTED: it would delete $to_delete of $in_backup files in the backup (limit ${MAX_DELETE_PERCENT}%). Check $LETTERS, or use --force."
  write_status fail too_many_deletions "would delete $to_delete of $in_backup files"
  exit 3
fi

log "Syncing $LETTERS -> $DEST ($to_delete deletions, $in_backup files already in the backup)"
aws_cmd s3 sync "$LETTERS" "$DEST" --delete --exclude '*.tmp' --only-show-errors

# Private rules (not in git). If it does not exist, nothing to do.
if [ -f "$DIR/rules/personal.md" ]; then
  aws_cmd s3 cp "$DIR/rules/personal.md" "s3://$BACKUP_BUCKET/${PREFIX}personal.md" --only-show-errors
fi

# How much the backup holds now (current versions only; old versions kept by the bucket are not counted).
# A failure here must not turn a good backup into a failed one, so it is allowed to come back empty.
totals=$({ aws_cmd s3 ls "s3://$BACKUP_BUCKET/${PREFIX}" --recursive --summarize || true; } | awk '/Total Objects:/ {o=$3} /Total Size:/ {b=$3} END {print b, o}')
write_status ok ok "synced $LETTERS" ${totals}
log "Backup finished."
