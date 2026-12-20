#!/usr/bin/env python3
"""Publica un alias mDNS (por defecto chismoso.local) via Avahi.

Asi cualquier dispositivo de la red local abre http://chismoso.local sin saber
la IP. No cambia el hostname de la PC. Si la IP cambia (DHCP, wifi), el alias
se vuelve a publicar solo.

Requiere avahi-daemon activo y python3-dbus / python3-gi (ya instalados).
"""
import os
import socket
import sys

import dbus
import dbus.mainloop.glib
from gi.repository import GLib

NAME = os.environ.get("CHISMOSO_MDNS_NAME", "chismoso.local")
CHECK_EVERY_S = 15

AVAHI = "org.freedesktop.Avahi"
IF_UNSPEC = -1
PROTO_INET = 0
PUBLISH_NO_REVERSE = 16  # no pelear con el registro inverso del hostname real

dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
bus = dbus.SystemBus()

group = None
published_ip = None


def current_ip():
    """IP de salida de la PC en la LAN (no envia ningun paquete)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def drop_group():
    global group, published_ip
    if group is not None:
        try:
            group.Reset()
            group.Free()
        except dbus.DBusException:
            pass
    group, published_ip = None, None


def publish(ip):
    global group, published_ip
    drop_group()
    server = dbus.Interface(bus.get_object(AVAHI, "/"), AVAHI + ".Server")
    path = server.EntryGroupNew()
    g = dbus.Interface(bus.get_object(AVAHI, path), AVAHI + ".EntryGroup")
    g.AddAddress(IF_UNSPEC, PROTO_INET, dbus.UInt32(PUBLISH_NO_REVERSE), NAME, ip)
    g.Commit()
    group, published_ip = g, ip
    print(f"publicado {NAME} -> {ip}", flush=True)


def tick():
    try:
        ip = current_ip()
        if ip is None:
            if published_ip is not None:
                print("sin red, retirando alias", flush=True)
                drop_group()
        elif ip != published_ip:
            publish(ip)
    except dbus.DBusException as e:
        # avahi reiniciado o aun no listo: se reintenta en el proximo ciclo
        print(f"avahi no disponible ({e.get_dbus_name()}), reintentando", flush=True)
        drop_group()
    return True  # mantener el temporizador


def main():
    tick()
    GLib.timeout_add_seconds(CHECK_EVERY_S, tick)
    try:
        GLib.MainLoop().run()
    except KeyboardInterrupt:
        pass
    finally:
        drop_group()


if __name__ == "__main__":
    sys.exit(main())
