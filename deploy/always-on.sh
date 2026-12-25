#!/usr/bin/env bash
# Keeps El Chismoso available with the lid closed.
#   - closing the lid does NOT suspend (logind)
#   - idle suspend is handled by GNOME (set separately, no sudo needed)
#   - wifi power saving off (otherwise mDNS is slow to answer)
# Usage:  sudo ./deploy/always-on.sh        (undo: sudo ./deploy/always-on.sh --revert)
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo $0" >&2; exit 1; }

LOGIND=/etc/systemd/logind.conf.d/chismoso.conf
NM=/etc/NetworkManager/conf.d/zz-chismoso-wifi-powersave.conf

reload_services() {
  systemctl kill -s HUP systemd-logind.service          # re-reads logind.conf without closing sessions
  systemctl reload NetworkManager.service || true
}

if [ "${1:-}" = "--revert" ]; then
  rm -f "$LOGIND" "$NM"
  reload_services
  echo "Reverted: closing the lid suspends again (unless you also changed the GNOME settings)."
  exit 0
fi

mkdir -p "$(dirname "$LOGIND")"
cat > "$LOGIND" <<'EOF'
# Created by El Chismoso: the service must stay alive with the lid closed.
[Login]
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
HandleLidSwitchDocked=ignore
IdleAction=ignore
EOF

cat > "$NM" <<'EOF'
# Created by El Chismoso: 2 = wifi power saving disabled.
[connection]
wifi.powersave = 2
EOF

reload_services

# Immediate effect on the wifi interface(s) (the file above covers the next boots)
for dev in $(iw dev 2>/dev/null | awk '$1=="Interface"{print $2}'); do
  iw dev "$dev" set power_save off || true
  echo "wifi $dev: $(iw dev "$dev" get power_save)"
done

echo
echo "Done. With the lid closed the computer stays on."
systemd-analyze cat-config systemd/logind.conf 2>/dev/null | grep -E '^(HandleLid|IdleAction)' || true
