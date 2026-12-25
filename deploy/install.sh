#!/usr/bin/env bash
# Installs El Chismoso as a system service (starts by itself with the computer).
# Usage:  sudo ./deploy/install.sh        (to remove it: sudo ./deploy/install.sh --uninstall)
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo $0" >&2; exit 1; }

RUN_USER="${SUDO_USER:-}"
[ -n "$RUN_USER" ] && [ "$RUN_USER" != root ] || { echo "Run it with sudo from your own user, not directly as root." >&2; exit 1; }

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNITS=(chismoso.service chismoso-mdns.service)

if [ "${1:-}" = "--uninstall" ]; then
  for u in "${UNITS[@]}"; do
    systemctl disable --now "$u" 2>/dev/null || true
    rm -f "/etc/systemd/system/$u"
  done
  systemctl daemon-reload
  echo "El Chismoso uninstalled."
  exit 0
fi

# Remove the previous version (back when it was called El Chivato), if present
for old in chivato.service chivato-mdns.service; do
  systemctl disable --now "$old" 2>/dev/null || true
  rm -f "/etc/systemd/system/$old"
done

for u in "${UNITS[@]}"; do
  sed -e "s|@USER@|$RUN_USER|g" -e "s|@DIR@|$DIR|g" "$DIR/deploy/$u" > "/etc/systemd/system/$u"
done

systemctl daemon-reload
systemctl enable "${UNITS[@]}"
# restart (not just start): if they were already running, they load the new code and path
systemctl restart "${UNITS[@]}"

echo
systemctl --no-pager --lines=0 status "${UNITS[@]}" | grep -E '●|Active:' || true
echo
echo "Done. Open http://chismoso.local from any device on your network."
