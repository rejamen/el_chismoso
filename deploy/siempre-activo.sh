#!/usr/bin/env bash
# Que El Chismoso siga disponible con la tapa cerrada.
#   - cerrar la tapa NO suspende (logind)
#   - sin suspension por inactividad lo gestiona GNOME (se ajusta aparte, sin sudo)
#   - ahorro de energia del wifi apagado (si no, mDNS tarda en contestar)
# Uso:  sudo ./deploy/siempre-activo.sh        (revertir: sudo ./deploy/siempre-activo.sh --revertir)
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Ejecuta con sudo: sudo $0" >&2; exit 1; }

LOGIND=/etc/systemd/logind.conf.d/chismoso.conf
NM=/etc/NetworkManager/conf.d/zz-chismoso-wifi-powersave.conf

recargar() {
  systemctl kill -s HUP systemd-logind.service          # relee logind.conf sin cerrar sesiones
  systemctl reload NetworkManager.service || true
}

if [ "${1:-}" = "--revertir" ]; then
  rm -f "$LOGIND" "$NM"
  recargar
  echo "Revertido: cerrar la tapa vuelve a suspender (si no cambias tambien los ajustes de GNOME)."
  exit 0
fi

mkdir -p "$(dirname "$LOGIND")"
cat > "$LOGIND" <<'EOF'
# Creado por El Chismoso: el servicio debe seguir vivo con la tapa cerrada.
[Login]
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
HandleLidSwitchDocked=ignore
IdleAction=ignore
EOF

cat > "$NM" <<'EOF'
# Creado por El Chismoso: 2 = ahorro de energia del wifi desactivado.
[connection]
wifi.powersave = 2
EOF

recargar

# Efecto inmediato en la(s) interfaz(ies) wifi (el archivo anterior cubre los proximos arranques)
for dev in $(iw dev 2>/dev/null | awk '$1=="Interface"{print $2}'); do
  iw dev "$dev" set power_save off || true
  echo "wifi $dev: $(iw dev "$dev" get power_save)"
done

echo
echo "Listo. Con la tapa cerrada la PC seguira encendida."
systemd-analyze cat-config systemd/logind.conf 2>/dev/null | grep -E '^(HandleLid|IdleAction)' || true
