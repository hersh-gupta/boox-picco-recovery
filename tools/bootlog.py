#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyserial"]
# ///
"""Reset an ESP32-S3 over its USB-Serial-JTAG port and print what it logs while booting.

Usage:
    python bootlog.py COM3            (Windows)
    python bootlog.py /dev/cu.usbmodem1101 --seconds 15   (macOS)

Needs pyserial (`pip install pyserial`), or run with `uv run bootlog.py COM3`.
Read-only apart from the reset.
"""
import argparse
import sys
import time

import serial

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("port")
parser.add_argument("--seconds", type=float, default=10)
args = parser.parse_args()

# Same hard reset esptool uses for USB-Serial-JTAG: pulse RTS with DTR low.
s = serial.Serial()
s.port = args.port
s.baudrate = 115200
s.dtr = False
s.rts = False
s.open()
s.rts = True
time.sleep(0.2)
s.rts = False
s.close()

# The port re-enumerates after the reset; keep reopening it until the time is up.
deadline = time.time() + args.seconds
buf = b""
while time.time() < deadline:
    try:
        with serial.Serial(args.port, 115200, timeout=0.2) as r:
            r.dtr = False
            r.rts = False
            while time.time() < deadline:
                buf += r.read(4096)
    except serial.SerialException:
        time.sleep(0.2)

sys.stdout.write(buf.decode("utf-8", "replace"))
print(f"\n--- captured {len(buf)} bytes in {args.seconds:g}s ---")
