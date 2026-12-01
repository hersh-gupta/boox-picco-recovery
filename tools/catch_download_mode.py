#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["esptool>=5", "pyserial"]
# ///
"""Get an ESP32-S3 Picco into download mode when its firmware has taken USB over.

The stock BOOX Tiles firmware switches the chip's USB from the built-in
USB-Serial-JTAG port to its own mass-storage device, so there is no COM port and
esptool can't reset the chip. The chip's ROM still turns the serial port on for
about a second after a real power-on, before the firmware starts. This script
waits for the port, resets the chip into ROM download mode within a few
milliseconds, and checks the ROM answers. The chip then waits there for esptool.

Usage:
    python catch_download_mode.py COM3
    python catch_download_mode.py COM3 --flash crosspoint-2.1.0rc-picco.bin
    python catch_download_mode.py                      (find the port by USB ID)

Start it, unplug the Picco, shut it down fully, then plug it back in (press power
if it doesn't turn on). Without --flash nothing is written. With --flash, the
image is written at 0xE0000 (change with --offset) and the chip restarts into it.

Needs esptool v5 and pyserial (`pip install esptool pyserial`), or run with
`uv run catch_download_mode.py COM3`.
"""
import argparse
import sys
import time

import serial
import serial.tools.list_ports

VID, PID = 0x303A, 0x1001  # Espressif USB-Serial-JTAG

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("port", nargs="?", help="serial port the Picco normally uses; omit to find it by USB ID")
parser.add_argument("--timeout", type=float, default=600, help="seconds to wait for the port (default 600)")
parser.add_argument("--flash", metavar="IMAGE", help="app image to write once in download mode")
parser.add_argument("--offset", default="0xE0000", help="where --flash writes (default 0xE0000)")
args = parser.parse_args()


def find_port():
    for p in serial.tools.list_ports.comports():
        if p.vid == VID and p.pid == PID:
            return p.device
    return None


def open_quiet(port):
    # DTR and RTS low before opening, so opening the port doesn't reset anything.
    s = serial.Serial()
    s.port = port
    s.baudrate = 115200
    s.dtr = False
    s.rts = False
    s.open()
    return s


print(f"Waiting up to {args.timeout:g}s for the serial port. Now unplug the Picco, shut it down fully, "
      "and plug it back in.", flush=True)
deadline = time.time() + args.timeout
s = None
while time.time() < deadline and s is None:
    try:
        # Opening a named port directly is much faster than listing ports.
        port = args.port or find_port()
        if port:
            s = open_quiet(port)
    except serial.SerialException:
        pass
    if s is None:
        time.sleep(0.003 if args.port else 0.02)
if s is None:
    print("The serial port never appeared. Make sure the Picco was fully off with the cable out, then try again.")
    sys.exit(2)

t0 = time.perf_counter()
try:
    # esptool's USB-Serial-JTAG download-mode reset, with 10 ms steps instead of
    # 100 ms so it finishes before the firmware takes USB back. Re-writing DTR
    # after RTS makes Windows' usbser.sys actually send the RTS change.
    def set_rts(v):
        s.rts = v
        s.dtr = s.dtr

    def set_dtr(v):
        s.dtr = v

    set_rts(False); set_dtr(False); time.sleep(0.01)                 # idle
    set_dtr(True); set_rts(False); time.sleep(0.01)                  # IO0 low
    set_rts(True); set_dtr(False); set_rts(True); time.sleep(0.01)  # reset
    set_dtr(False); set_rts(False)                                   # out of reset
    s.close()
except Exception as e:
    print(f"Missed it: the port went away {time.perf_counter() - t0:.3f}s into the reset ({e!r}). Try again.")
    sys.exit(3)
print(f"Reset into download mode sent {time.perf_counter() - t0:.3f}s after the port appeared.", flush=True)

# The chip re-enumerates after the reset.
time.sleep(1.0)
end = time.time() + 10
while time.time() < end and not find_port():
    time.sleep(0.05)
port = find_port()
if not port:
    print("Missed it: the port didn't come back, so the firmware started first. Try again.")
    sys.exit(4)

import esptool  # noqa: E402  (only needed once the port is caught)

try:
    esptool.main(["--port", port, "--before", "no-reset", "--after", "no-reset", "--no-stub", "read-mac"])
except SystemExit as e:
    if e.code:
        print("Missed it: the ROM bootloader didn't answer. Try again.")
        sys.exit(5)

if not args.flash:
    print(f"\nIn download mode on {port}. Use esptool with --after no-reset to keep it here;")
    print("the default --after hard-reset starts the firmware again.")
    sys.exit(0)

print(f"\nIn download mode on {port}. Writing {args.flash} at {args.offset}.", flush=True)
try:
    esptool.main(["--port", port, "--baud", "921600", "write-flash", args.offset, args.flash])
except SystemExit as e:
    if e.code:
        print("Write failed. The chip is probably still in download mode: run esptool write-flash directly.")
        sys.exit(6)
print("Written and verified; the chip has restarted into it.")
