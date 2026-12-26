#!/usr/bin/env bash
# Restores the backup made by tools/backup.sh: letters/ and rules/personal.md.
#
# Usage:  tools/restore.sh [--root DIR]
#   --root DIR   restore into DIR/letters and DIR/rules/personal.md (default: this repo).
#                Use another folder to try a restore without touching your real data.
# It refuses to write over a letters/ folder that already has content.
# For a real restore, stop the service first:  sudo systemctl stop chismoso
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="$DIR"
if [ "${1:-}" = "--root" ]; then ROOT="${2:?--root needs a folder}"; fi

CONFIG="${CHISMOSO_BACKUP_CONFIG:-$DIR/backup.env}"
[ -f "$CONFIG" ] || { echo "No config file at $CONFIG (copy backup.env.example to backup.env)." >&2; exit 2; }
# shellcheck source=/dev/null
. "$CONFIG"
: "${BACKUP_BUCKET:?BACKUP_BUCKET is not set in $CONFIG}"
PROFILE="${BACKUP_PROFILE:-chismoso}"
REGION="${BACKUP_REGION:-}"
PREFIX="${BACKUP_PREFIX:-}"; [ -z "$PREFIX" ] || PREFIX="${PREFIX%/}/"

AWS="$(command -v aws || true)"
[ -n "$AWS" ] || AWS=/snap/bin/aws
[ -x "$AWS" ] || { echo "aws cli not found." >&2; exit 2; }
aws_cmd() { "$AWS" --profile "$PROFILE" ${REGION:+--region "$REGION"} "$@"; }

if [ -d "$ROOT/letters" ] && [ -n "$(ls -A "$ROOT/letters")" ]; then
  echo "$ROOT/letters already has content; I will not write over it. Move it aside or use --root." >&2
  exit 3
fi

mkdir -p "$ROOT/letters" "$ROOT/rules"
echo "Restoring letters into $ROOT/letters ..."
aws_cmd s3 sync "s3://$BACKUP_BUCKET/${PREFIX}letters" "$ROOT/letters" --only-show-errors

if [ -e "$ROOT/rules/personal.md" ]; then
  echo "rules/personal.md already exists in $ROOT; left as it is."
elif aws_cmd s3 cp "s3://$BACKUP_BUCKET/${PREFIX}personal.md" "$ROOT/rules/personal.md" --only-show-errors 2>/dev/null; then
  echo "Restored rules/personal.md."
else
  echo "No personal.md in the backup (fine if you never had one)."
fi
echo "Done. Start the service again:  sudo systemctl start chismoso"
