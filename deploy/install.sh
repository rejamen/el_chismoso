#!/usr/bin/env bash
# Instala El Chismoso como servicio del sistema (arranca solo con la PC).
# Uso:  sudo ./deploy/install.sh        (para quitarlo: sudo ./deploy/install.sh --uninstall)
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Ejecuta con sudo: sudo $0" >&2; exit 1; }

RUN_USER="${SUDO_USER:-}"
[ -n "$RUN_USER" ] && [ "$RUN_USER" != root ] || { echo "Ejecutalo con sudo desde tu usuario, no como root directo." >&2; exit 1; }

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNITS=(chismoso.service chismoso-mdns.service)

if [ "${1:-}" = "--uninstall" ]; then
  for u in "${UNITS[@]}"; do
    systemctl disable --now "$u" 2>/dev/null || true
    rm -f "/etc/systemd/system/$u"
  done
  systemctl daemon-reload
  echo "El Chismoso desinstalado."
  exit 0
fi

# Quitar la version anterior (cuando se llamaba El Chivato), si existe
for old in chivato.service chivato-mdns.service; do
  systemctl disable --now "$old" 2>/dev/null || true
  rm -f "/etc/systemd/system/$old"
done

for u in "${UNITS[@]}"; do
  sed -e "s|@USER@|$RUN_USER|g" -e "s|@DIR@|$DIR|g" "$DIR/deploy/$u" > "/etc/systemd/system/$u"
done

systemctl daemon-reload
systemctl enable "${UNITS[@]}"
# restart (no solo start): si ya estaban corriendo, cargan el codigo y la ruta nuevos
systemctl restart "${UNITS[@]}"

echo
systemctl --no-pager --lines=0 status "${UNITS[@]}" | grep -E '●|Active:' || true
echo
echo "Listo. Abre http://chismoso.local desde cualquier dispositivo de tu red."
