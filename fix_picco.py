#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["esptool>=5,<6", "pyserial"]
# ///
"""Fix a BOOX Picco that won't start, or that has lost BOOX's recovery mode.

Plug the Picco into this computer with a USB cable and run:

    uv run fix_picco.py

It backs up the Picco first, checks what's wrong, and tells you what it will
change. Nothing is written until you type "y".

Other uses:
    uv run fix_picco.py --app FILE         also install this firmware (for example CrossPoint)
    uv run fix_picco.py --restore FILE     put one of your backups back exactly as it was
    uv run fix_picco.py --check FILE       check a backup file; no Picco needed
    uv run fix_picco.py --port PORT        pick the Picco when more than one is plugged in
"""
import argparse
import binascii
import hashlib
import struct
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import serial
import serial.tools.list_ports

HERE = Path(__file__).resolve().parent
IMAGES = HERE / "images"
DOWNLOADS = HERE / "downloads"
BACKUPS = HERE / "backups"

VID, PID = 0x303A, 0x1001          # the ESP32-S3's built-in USB serial port
FLASH_SIZE = 0x1000000             # 16 MB
ESP32S3_CHIP_ID = 9

# The Picco's stock storage layout: (name, type, subtype, offset, size).
STOCK_LAYOUT = [
    ("nvs",      1, 0x02, 0x9000,   0xC000),
    ("otadata",  1, 0x00, 0x15000,  0x2000),
    ("safeboot", 0, 0x00, 0x20000,  0xC0000),
    ("app",      0, 0x10, 0xE0000,  0xE70000),
    ("spiffs",   1, 0x82, 0xF50000, 0x80000),
    ("coredump", 1, 0x03, 0xFD0000, 0x10000),
]
BOOTLOADER, TABLE, SETTINGS, STARTUP, RECOVERY, APP = 0x0, 0x8000, 0x9000, 0x15000, 0x20000, 0xE0000
SETTINGS_SIZE = 0xC000
APP_MAX = 0xE70000

# BOOX's own start-up code and recovery app, taken from an untouched Picco with its settings removed.
PARTS_URL = "https://github.com/hersh-gupta/boox-picco-recovery/releases/download/boox-stock-parts/"
BOOX_BOOTLOADER = ("picco-stock-bootloader.bin", PARTS_URL + "picco-stock-bootloader.bin",
                   "sha256", "1821163a9fd34bb6accb6ddfbedf1c6b0b865e23bdaa6829774051fb996c5364")
BOOX_RECOVERY = ("picco-stock-safeboot.bin", PARTS_URL + "picco-stock-safeboot.bin",
                 "sha256", "d1f4bf867490969698472d864e98960f9c4b5fe332bab4f7d1dcc65a836ff0fa")
# BOOX's own reading software (Tiles v1.1.1), straight from BOOX's download server.
BOOX_TILES = ("boox-tiles-v1.1.1.bin",
              "https://firmware-us.boox.com/nanoreader/160a4af61ce87b52274b03d141884ca8.bin",
              "md5", "160a4af61ce87b52274b03d141884ca8")


class Stop(Exception):
    """A problem explained to the user in plain words."""


def say(text=""):
    print(text, flush=True)


def step(n, total, text):
    say(f"\n[{n}/{total}] {text}")


# ---------------------------------------------------------------- files

def digest(algo, data):
    return hashlib.new(algo, data).hexdigest()


def kit_file(name):
    """One of the kit's own files in images/, checked against images/SHA256SUMS.txt."""
    sums = {}
    for line in (IMAGES / "SHA256SUMS.txt").read_text().splitlines():
        if line.strip():
            h, f = line.split()
            sums[f.lstrip("*")] = h
    data = (IMAGES / name).read_bytes()
    if digest("sha256", data) != sums.get(name):
        raise Stop(f"The kit's file images/{name} is damaged. Download the kit again.")
    return data


def download(name, url, algo, expected):
    """Fetch a file once, keep it in downloads/, and check it. Returns None if that fails."""
    path = DOWNLOADS / name
    if path.exists() and digest(algo, path.read_bytes()) == expected:
        return path.read_bytes()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "boox-picco-recovery"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
    except Exception as e:
        say(f"    Couldn't download {name} ({e}).")
        return None
    if digest(algo, data) != expected:
        say(f"    The downloaded {name} isn't the expected file, so it won't be used.")
        return None
    DOWNLOADS.mkdir(exist_ok=True)
    path.write_bytes(data)
    return data


def get_boox_parts():
    say("    Getting BOOX's start-up code and recovery app...")
    bl = download(*BOOX_BOOTLOADER)
    rec = download(*BOOX_RECOVERY)
    if bl and rec:
        say("    Got them.")
        return bl, rec
    say("    Carrying on without them: your Picco can still be fixed, but BOOX's recovery")
    say("    screen won't come back. Check your internet connection and run this again later.")
    return None, None


# ---------------------------------------------------------------- reading flash images

def is_blank(b):
    return len(b) > 0 and b.count(0xFF) == len(b)


def parse_image(img, off):
    """Describe the ESP32 program image at `off`."""
    if off + 24 > len(img) or is_blank(img[off:off + 64]):
        return {"ok": False, "status": "blank"}
    h = img[off:off + 24]
    if h[0] != 0xE9:
        return {"ok": False, "status": "not a program"}
    info = {"status": "image", "size_code": h[3] >> 4, "chip": struct.unpack_from("<H", h, 12)[0]}
    desc = img[off + 0x20: off + 0x20 + 144]
    if len(desc) == 144 and struct.unpack_from("<I", desc, 0)[0] == 0xABCD5432:
        info["app"] = True
        info["version"] = desc[16:48].split(b"\0")[0].decode("utf-8", "replace")
        info["project"] = desc[48:80].split(b"\0")[0].decode("utf-8", "replace")
    p = off + 24
    try:
        for _ in range(h[1]):
            _, length = struct.unpack_from("<II", img, p)
            p += 8 + length
    except struct.error:
        info["ok"] = False
        return info
    p = (p + 1 + 15) & ~15
    info["hash_ok"] = None
    if h[23] == 1:
        info["hash_ok"] = p + 32 <= len(img) and hashlib.sha256(img[off:p]).digest() == img[p:p + 32]
        p += 32
    info["length"] = p - off
    info["ok"] = info["hash_ok"] is not False
    return info


def parse_table(img):
    parts = []
    for i in range(0, 0xC00, 32):
        e = img[TABLE + i: TABLE + i + 32]
        if e[:2] == b"\xaa\x50":
            name = e[12:28].split(b"\0")[0].decode("ascii", "replace")
            parts.append((name, e[2], e[3], *struct.unpack_from("<II", e, 4)))
        elif e[:2] == b"\xeb\xeb":
            if e[16:32] != hashlib.md5(img[TABLE:TABLE + i]).digest():
                return None
            return parts
        else:
            break
    return parts


def startup_choice(img):
    """True if the start-up setting (otadata) points at the app slot."""
    for k in range(2):
        e = img[STARTUP + k * 0x1000: STARTUP + k * 0x1000 + 32]
        if is_blank(e):
            continue
        seq, = struct.unpack_from("<I", e, 0)
        state, crc = struct.unpack_from("<II", e, 24)
        if crc == (binascii.crc32(struct.pack("<I", seq), 0xFFFFFFFF) & 0xFFFFFFFF) and state not in (3, 4):
            return True
    return False


def check_app_file(data, name):
    """Make sure a firmware file is a Picco app image, not a merged or foreign one."""
    info = parse_image(data, 0)
    if info["status"] != "image":
        raise Stop(f"{name} isn't a firmware file.")
    if info["chip"] != ESP32S3_CHIP_ID:
        raise Stop(f"{name} was made for a different chip, not the Picco's ESP32-S3.")
    if not info.get("app"):
        raise Stop(f"{name} is a full or merged image, not the app-only file the Picco needs.\n"
                   "For CrossPoint use crosspoint-...-picco.bin; for inx-pro use picco.bin.")
    if len(data) > APP_MAX:
        raise Stop(f"{name} is too big for the Picco.")
    if not info["ok"]:
        raise Stop(f"{name} is damaged (its checksum doesn't match).")


# ---------------------------------------------------------------- deciding what to fix

def plan_fixes(img, boox_bl, boox_rec, app_file):
    """Return (what we found, what to change, whether firmware is still needed)."""
    found, changes = [], []
    bl = parse_image(img, BOOTLOADER)
    bl_ok = bl["ok"] and bl["status"] == "image" and bl["size_code"] == 4
    table = parse_table(img)
    table_ok = table == STOCK_LAYOUT
    rec = parse_image(img, RECOVERY)
    rec_ok = rec["ok"] and rec.get("app", False)
    app = parse_image(img, APP)
    app_ok = app["ok"] and app.get("app", False)
    choice_ok = table_ok and startup_choice(img)

    if not bl_ok:
        why = " (it's for a device with a different amount of storage)" if bl["status"] == "image" else ""
        found.append(f"PROBLEM: the start-up code (bootloader) is wrong{why}.")
    if not table_ok:
        found.append("PROBLEM: the storage map (partition table) isn't the Picco's.")
    found.append("OK: BOOX's recovery app is there." if rec_ok else "MISSING: BOOX's recovery app.")
    if app_ok and app.get("project") == "picco":
        found.append(f"OK: reading software found (BOOX's own software, version {app.get('version')}).")
    elif app_ok:
        found.append("OK: reading software found.")
    else:
        found.append("MISSING: working reading software (firmware).")
    if table_ok and app_ok and not choice_ok:
        found.append("PROBLEM: the Picco isn't set to start its reading software.")

    if not bl_ok or (boox_bl and not rec_ok and img[:len(boox_bl)] != boox_bl):
        if boox_bl:
            changes.append(("Put back BOOX's start-up code (bootloader)", BOOTLOADER, boox_bl))
        else:
            changes.append(("Write a working start-up code (bootloader)", BOOTLOADER,
                            kit_file("bootloader-16MB.bin")))
    if not table_ok:
        changes.append(("Write the Picco's storage map (partition table)", TABLE,
                        kit_file("partitions-picco-stock.bin")))
        changes.append(("Clear the settings area (it holds leftovers from the wrong file)", SETTINGS, None))
    if not rec_ok and boox_rec:
        changes.append(("Put back BOOX's recovery app", RECOVERY, boox_rec))
    if app_file:
        changes.append((f"Install the reading software {app_file[0]}", APP, app_file[1]))
    if not table_ok or not choice_ok:
        changes.append(("Set the Picco to start its reading software", STARTUP, kit_file("otadata-ota0.bin")))
    need_firmware = not app_ok and not app_file
    return found, changes, need_firmware


def ask_for_firmware():
    say("\n    Your Picco needs reading software (firmware). Which one should I install?")
    say("      1) BOOX's own software, Tiles v1.1.1, downloaded from BOOX   (recommended)")
    say("      2) A firmware file you already have, for example CrossPoint")
    while True:
        choice = input("    Type 1 or 2 and press Enter: ").strip()
        if choice == "1":
            say("    Downloading BOOX Tiles v1.1.1 from BOOX (about 10 MB)...")
            data = download(*BOOX_TILES)
            if not data:
                raise Stop("Couldn't download BOOX's software. Check your internet connection and try again.")
            check_app_file(data, "BOOX Tiles v1.1.1")
            return ("BOOX Tiles v1.1.1", data)
        if choice == "2":
            path = input("    Drag the file into this window (or type its path) and press Enter: ")
            path = Path(path.strip().strip('"').strip("'").replace("\\ ", " "))
            if not path.is_file():
                say(f"    Can't find {path}. Try again.")
                continue
            data = path.read_bytes()
            check_app_file(data, path.name)
            return (path.name, data)


# ---------------------------------------------------------------- talking to the Picco

def picco_ports():
    return [p.device for p in serial.tools.list_ports.comports() if p.vid == VID and p.pid == PID]


def open_quiet(port):
    # DTR and RTS low before opening, so opening the port doesn't reset the chip.
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 0.2
    s.dtr = False
    s.rts = False
    s.open()
    return s


def permission_help(port):
    return (f"Linux won't let the script open {port}.\n"
            "Add yourself to the serial-port group, then log out and back in (or restart):\n"
            "    sudo usermod -a -G dialout $USER      (Ubuntu, Debian, Mint, Fedora)\n"
            "    sudo usermod -a -G uucp $USER         (Arch, Manjaro)")


def reset_into_download_mode(port):
    """Send the USB reset that makes the chip wait for new software.

    Returns True when sent, "busy" when the port is there but won't open (the Picco is
    asleep, or another program has it), and False when the port has gone away."""
    try:
        s = open_quiet(port)
    except (serial.SerialException, OSError) as e:
        msg = str(e)
        if sys.platform.startswith("linux") and "Permission denied" in msg:
            raise Stop(permission_help(port))
        if "ermission" in msg or "denied" in msg or "busy" in msg or "not functioning" in msg:
            return "busy"
        return False
    try:
        def set_rts(v):
            s.rts = v
            s.dtr = s.dtr      # makes Windows actually send the change
        set_rts(False); s.dtr = False; time.sleep(0.01)
        s.dtr = True; set_rts(False); time.sleep(0.01)
        set_rts(True); s.dtr = False; set_rts(True); time.sleep(0.01)
        s.dtr = False; set_rts(False)
        s.close()
        return True
    except Exception:
        return False


def connect(port_choice, timeout=900):
    """Find the Picco and get it ready to be read and written. Returns (esp, port)."""
    from esptool.cmds import attach_flash, detect_chip, run_stub
    say("    Looking for your Picco...")
    deadline = time.time() + timeout
    hint_at = time.time() + 4
    hinted = False
    busy_since, busy_hinted = None, False
    while time.time() < deadline:
        ports = [port_choice] if port_choice else picco_ports()
        if len(ports) > 1:
            raise Stop("More than one Picco is plugged in. Unplug the others, or pick one with --port:\n    "
                       + "\n    ".join(ports))
        sent = reset_into_download_mode(ports[0]) if ports else False
        if sent == "busy":
            busy_since = busy_since or time.time()
            if not busy_hinted and time.time() - busy_since > 3:
                say("\n    Your Picco is plugged in but not answering. It's probably asleep.")
                say("    Press its power button to wake it. If that doesn't help: unplug it, turn it")
                say("    fully off, and plug it back in. (Also close any web flasher page that might")
                say("    be connected to it.)\n")
                busy_hinted = hinted = True
            time.sleep(0.02)
            continue
        busy_since = None
        if sent:
            time.sleep(1.0)
            port = None
            for _ in range(200):                     # the port comes back after the reset
                present = picco_ports()
                if port_choice:
                    port = port_choice if port_choice in present else None
                else:
                    port = next(iter(present), None)
                if port:
                    break
                time.sleep(0.05)
            if port:
                try:
                    esp = detect_chip(port, 115200, connect_mode="no-reset", connect_attempts=2)
                    esp = run_stub(esp)
                    attach_flash(esp)
                    esp.flash_set_parameters(FLASH_SIZE)
                    return esp, port
                except Exception:
                    pass
            say("    Missed it. Unplug the Picco, turn it fully off, and plug it in again.")
            hinted = True
            time.sleep(2)
            continue
        if not hinted and time.time() > hint_at:
            say("\n    Can't see it yet. Your Picco may be running BOOX's own software, which hides it.")
            say("    Do this, and the script will catch it as it starts up:")
            say("      1. Unplug the USB cable.")
            say("      2. Turn the Picco fully off (hold the power button), not just to sleep.")
            say("      3. Plug the cable back in. Press power if it doesn't turn on by itself.")
            say("    Also check that the cable carries data (some cables only charge).\n")
            hinted = True
        time.sleep(0.003 if port_choice else 0.02)
    raise Stop("Couldn't find the Picco. Check the cable and try again.")


def mac_of(esp):
    return ":".join(f"{b:02x}" for b in esp.read_mac())


def md5_on_device(esp, addr, size):
    v = esp.flash_md5sum(addr, size)
    return v.hex() if isinstance(v, (bytes, bytearray)) else str(v).lower()


def read_whole_flash(esp):
    from esptool.cmds import read_flash
    data = bytearray()
    chunk = 0x100000
    for addr in range(0, FLASH_SIZE, chunk):
        data += read_flash(esp, addr, chunk, no_progress=True)
        say(f"    {100 * (addr + chunk) // FLASH_SIZE:3d}%")
    if md5_on_device(esp, 0, FLASH_SIZE) != hashlib.md5(data).hexdigest():
        raise Stop("The backup doesn't match what's on the Picco. Nothing was changed. Run the script again.")
    return bytes(data)


def write_part(esp, addr, data, size=None):
    from esptool.cmds import erase_region, write_flash
    if data is None:
        erase_region(esp, addr, size)
        expected = hashlib.md5(b"\xff" * size).hexdigest()
        length = size
    else:
        write_flash(esp, [(addr, data)])
        expected = hashlib.md5(data).hexdigest()
        length = len(data)
    if md5_on_device(esp, addr, length) != expected:
        raise Stop("A write didn't check out.")


def restart_and_watch(esp, port, seconds=12):
    """Restart the Picco and collect what it prints while starting."""
    from esptool.cmds import reset_chip
    reset_chip(esp, "hard-reset")
    try:
        esp._port.close()
    except Exception:
        pass
    deadline = time.time() + seconds
    log = b""
    while time.time() < deadline:
        ports = picco_ports()
        p = port if port in ports else next(iter(ports), None)
        if p is None:
            time.sleep(0.05)
            continue
        try:
            s = open_quiet(p)
            try:
                while time.time() < deadline:
                    log += s.read(4096)
            finally:
                s.close()
        except (serial.SerialException, OSError):
            time.sleep(0.05)
    return log


def describe_boot(log):
    if b"Detected size(16384k) smaller" in log:
        return "It's still not starting properly (wrong start-up code). Please report this."
    if log.count(b"ESP-ROM") >= 3 or log.count(b"Rebooting") >= 2:
        return "It seems to be restarting over and over. Check the screen."
    if log:
        return "It started up."
    return "It restarted. (BOOX's own software doesn't print anything, so check the screen.)"


# ---------------------------------------------------------------- main

def save_backup(data, mac, label):
    BACKUPS.mkdir(exist_ok=True)
    path = BACKUPS / f"picco-{mac.replace(':', '')}-{label}-{datetime.now():%Y%m%d-%H%M%S}.bin"
    path.write_bytes(data)
    return path


def show_plan(found, changes, need_firmware=False):
    if found:
        say("\n    What I found:")
    for f in found:
        say(f"      {f}")
    if changes or need_firmware:
        say("\n    What I'll change:")
        for desc, _, _ in changes:
            say(f"      - {desc}")
        if need_firmware:
            say("      - Install reading software (I'll ask which one)")
        say("    Everything else (your books, the SD card, the rest of the Picco) stays as it is.")


def run_check(path, app_path):
    img = Path(path).read_bytes()
    if len(img) != FLASH_SIZE:
        raise Stop(f"{path} isn't a full 16 MB Picco backup.")
    boox_bl, boox_rec = get_boox_parts()
    app_file = None
    if app_path:
        data = Path(app_path).read_bytes()
        check_app_file(data, Path(app_path).name)
        app_file = (Path(app_path).name, data)
    found, changes, need_firmware = plan_fixes(img, boox_bl, boox_rec, app_file)
    show_plan(found, changes, need_firmware)
    if not changes and not need_firmware:
        say("\n    Nothing needs fixing.")


def run_restore(esp, port, mac, path):
    data = Path(path).read_bytes()
    if len(data) != FLASH_SIZE:
        raise Stop(f"{path} isn't a full 16 MB Picco backup.")
    if mac.replace(":", "") not in Path(path).name:
        say(f"\n    Careful: {Path(path).name} doesn't look like a backup of this Picco ({mac}).")
        say("    Restoring another Picco's backup copies its settings and Wi-Fi details too.")
    if input("\n    Put this backup back onto the Picco? Type y and press Enter: ").strip().lower() != "y":
        raise Stop("Cancelled. Nothing was changed.")
    say("    Writing the backup (about 3 minutes)...")
    write_part(esp, 0, data)
    say("    Done. Restarting the Picco...")
    say("    " + describe_boot(restart_and_watch(esp, port)))


def run_fix(args):
    total = 5
    step(1, total, "Getting the files the fix needs")
    boox_bl, boox_rec = get_boox_parts()
    app_file = None
    if args.app:
        data = Path(args.app).read_bytes()
        check_app_file(data, Path(args.app).name)
        app_file = (Path(args.app).name, data)

    step(2, total, "Connecting to your Picco")
    esp, port = connect(args.port)
    mac = mac_of(esp)
    say(f"    Connected (Picco ID {mac}).")

    if args.restore:
        run_restore(esp, port, mac, args.restore)
        return

    step(3, total, "Backing up everything on the Picco (about 2 minutes)")
    img = read_whole_flash(esp)
    backup = save_backup(img, mac, "before-fix")
    say(f"    Saved: {backup}")
    say("    Keep this file. It can put your Picco back exactly as it was.")

    step(4, total, "Checking what's wrong")
    found, changes, need_firmware = plan_fixes(img, boox_bl, boox_rec, app_file)
    show_plan(found, changes, need_firmware)
    if need_firmware:
        app_file = ask_for_firmware()
        found, changes, need_firmware = plan_fixes(img, boox_bl, boox_rec, app_file)
        show_plan([], changes)

    if not changes:
        say("\n    Nothing needs fixing. Restarting the Picco...")
        say("    " + describe_boot(restart_and_watch(esp, port)))
        return

    answer = input("\n    Make these changes? Type y and press Enter (anything else cancels): ")
    if answer.strip().lower() != "y":
        say("    Cancelled. Nothing was changed. Restarting the Picco...")
        restart_and_watch(esp, port, seconds=1)
        return

    step(5, total, "Fixing")
    for desc, addr, data in changes:
        say(f"    {desc}..." + (" (this can take a minute)" if addr == APP else ""))
        try:
            write_part(esp, addr, data, SETTINGS_SIZE if data is None else None)
        except Exception as e:
            raise Stop(f"That step failed ({e}).\nYour backup is safe. To put the Picco back as it was, run:\n"
                       f"    uv run fix_picco.py --restore \"{backup}\"")
    say("    All changes written and checked. Restarting the Picco...")
    say("    " + describe_boot(restart_and_watch(esp, port)))
    say("\nDone! Your backup from before the fix is in:")
    say(f"    {backup}")
    if boox_rec:
        say("\nBOOX's recovery screen is back. While BOOX's own software is running, hold Power and Up")
        say("for about 10 seconds to reach it. (Other firmware such as CrossPoint ignores that shortcut.)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--app", metavar="FILE", help="also install this firmware file (app-only Picco build)")
    ap.add_argument("--restore", metavar="FILE", help="put a full backup back onto the Picco")
    ap.add_argument("--check", metavar="FILE", help="check a backup file without a Picco")
    ap.add_argument("--port", help="the Picco's serial port, if more than one is plugged in")
    args = ap.parse_args()

    from esptool.logger import log
    log.set_verbosity("silent")

    say("BOOX Picco fix")
    say("==============")
    say("This backs up your Picco, checks it, and fixes only what's broken.")
    say("Nothing is changed until you say yes.")
    try:
        if args.check:
            run_check(args.check, args.app)
        else:
            run_fix(args)
    except Stop as e:
        say(f"\n{e}")
        sys.exit(1)
    except KeyboardInterrupt:
        say("\nStopped.")
        sys.exit(1)
    except Exception as e:
        say(f"\nSomething went wrong: {e}")
        say("If the Picco was unplugged, plug it back in and run this again. Any backup already made is kept.")
        sys.exit(1)


if __name__ == "__main__":
    main()
