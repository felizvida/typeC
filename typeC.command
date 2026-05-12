#!/bin/sh
cd "$(dirname "$0")" || exit 1
exec /usr/bin/env python3 usb_cable_inspector_gui.py
