#!/usr/bin/env python3
"""Publishes an mDNS alias (chismoso.local by default) through Avahi.

This way any device on the local network can open http://chismoso.local without
knowing the IP. It does not change the computer's hostname. If the IP changes
(DHCP, wifi), the alias is published again by itself.

Requires avahi-daemon running and python3-dbus / python3-gi (already installed).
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
PUBLISH_NO_REVERSE = 16  # do not fight with the reverse record of the real hostname

dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
bus = dbus.SystemBus()

group = None
published_ip = None


def current_ip():
    """Outgoing IP of the computer on the LAN (sends no packet)."""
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
    print(f"published {NAME} -> {ip}", flush=True)


def tick():
    try:
        ip = current_ip()
        if ip is None:
            if published_ip is not None:
                print("no network, removing alias", flush=True)
                drop_group()
        elif ip != published_ip:
            publish(ip)
    except dbus.DBusException as e:
        # avahi restarted or not ready yet: retried on the next cycle
        print(f"avahi not available ({e.get_dbus_name()}), retrying", flush=True)
        drop_group()
    return True  # keep the timer running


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
