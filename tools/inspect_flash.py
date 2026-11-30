#!/usr/bin/env python3
"""Inspect a BOOX Picco (ESP32-S3, 16 MB) flash dump and say what's wrong with it.

Usage:
    python inspect_flash.py backup.bin

Reads the bootloader header, partition table, otadata and app images, compares
them with the stock Picco layout, and prints a verdict. Read-only; no
dependencies beyond the Python standard library.
"""
import binascii
import hashlib
import struct
import sys

# Stock Picco layout: (label, type, subtype, offset, size).
# Source: crosspoint-reader partitions_picco.csv ("read from a retail unit"),
# identical to inx-pro partitions_picco_recovery.csv.
STOCK_LAYOUT = [
    ("nvs",      1, 0x02, 0x9000,   0xC000),
    ("otadata",  1, 0x00, 0x15000,  0x2000),
    ("safeboot", 0, 0x00, 0x20000,  0xC0000),
    ("app",      0, 0x10, 0xE0000,  0xE70000),
    ("spiffs",   1, 0x82, 0xF50000, 0x80000),
    ("coredump", 1, 0x03, 0xFD0000, 0x10000),
]
PICCO_FLASH_SIZE_CODE = 4  # 16 MB

FLASH_SIZES = {0: "1MB", 1: "2MB", 2: "4MB", 3: "8MB", 4: "16MB", 5: "32MB", 6: "64MB", 7: "128MB"}
FLASH_MODES = {0: "QIO", 1: "QOUT", 2: "DIO", 3: "DOUT"}
APP_SUB = {0x00: "factory", 0x20: "test", **{0x10 + i: f"ota_{i}" for i in range(16)}}
DATA_SUB = {0x00: "ota", 0x01: "phy", 0x02: "nvs", 0x03: "coredump", 0x04: "nvs_keys",
            0x05: "efuse", 0x81: "fat", 0x82: "spiffs", 0x83: "littlefs"}
OTA_STATES = {0: "NEW", 1: "PENDING_VERIFY", 2: "VALID", 3: "INVALID", 4: "ABORTED", 0xFFFFFFFF: "UNDEFINED"}


def cstr(b):
    return b.split(b"\0", 1)[0].decode("utf-8", "replace")


def is_blank(b):
    return len(b) > 0 and all(x == 0xFF for x in b)


def parse_image(img, off):
    """Describe the ESP image at `off` (bootloader or app)."""
    if off + 24 > len(img):
        return {"status": "beyond end of dump"}
    if is_blank(img[off:off + 64]):
        return {"status": "blank"}
    h = img[off:off + 24]
    if h[0] != 0xE9:
        return {"status": "not an image"}
    info = {"status": "image", "mode": FLASH_MODES.get(h[2], hex(h[2])),
            "size_code": h[3] >> 4, "size": FLASH_SIZES.get(h[3] >> 4, "?")}
    desc = img[off + 0x20: off + 0x20 + 144]
    if len(desc) == 144 and struct.unpack_from("<I", desc, 0)[0] == 0xABCD5432:
        info["version"] = cstr(desc[16:48])
        info["idf"] = cstr(desc[112:144])
    p = off + 24
    try:
        for _ in range(h[1]):
            _, length = struct.unpack_from("<II", img, p)
            p += 8 + length
    except struct.error:
        return info
    p = (p + 1 + 15) & ~15  # checksum byte, padded to 16
    if h[23] == 1:  # SHA-256 appended
        if p + 32 <= len(img):
            info["hash_ok"] = hashlib.sha256(img[off:p]).digest() == img[p:p + 32]
        p += 32
    info["length"] = p - off
    return info


def describe(info):
    if info["status"] != "image":
        return info["status"]
    s = f"image, header says {info['size']} {info['mode']}"
    if "length" in info:
        s += f", {info['length']} bytes"
    if "hash_ok" in info:
        s += ", hash OK" if info["hash_ok"] else ", HASH BAD"
    if "version" in info:
        s += f", version {info['version']!r}, IDF {info['idf']}"
    return s


def parse_table(img):
    parts, md5_ok = [], None
    for i in range(0, 0xC00, 32):
        e = img[0x8000 + i: 0x8000 + i + 32]
        if e[:2] == b"\xaa\x50":
            t, st, off, size = e[2], e[3], *struct.unpack_from("<II", e, 4)
            parts.append((cstr(e[12:28]), t, st, off, size))
        elif e[:2] == b"\xeb\xeb":
            md5_ok = e[16:32] == hashlib.md5(img[0x8000:0x8000 + i]).digest()
        else:
            break
    return parts, md5_ok


def selected_ota_slot(img, otadata_off, ota_count):
    best = None
    for k in range(2):
        e = img[otadata_off + k * 0x1000: otadata_off + k * 0x1000 + 32]
        if len(e) < 32 or is_blank(e):
            continue
        seq, = struct.unpack_from("<I", e, 0)
        state, crc = struct.unpack_from("<II", e, 24)
        valid = crc == (binascii.crc32(struct.pack("<I", seq), 0xFFFFFFFF) & 0xFFFFFFFF)
        print(f"  otadata sector {k}: seq={seq} state={OTA_STATES.get(state, hex(state))} "
              f"crc {'OK' if valid else 'BAD'}")
        if valid and state not in (3, 4) and (best is None or seq > best):
            best = seq
    if best is None or ota_count == 0:
        return None
    return (best - 1) % ota_count


def main(path):
    img = open(path, "rb").read()
    print(f"{path}: {len(img)} bytes{'' if len(img) == 0x1000000 else ' (not a full 16 MB dump)'}\n")
    problems, notes = [], []

    bl = parse_image(img, 0x0)
    print("bootloader @0x0:", describe(bl))
    if bl["status"] != "image":
        problems.append("No bootloader at 0x0.")
    else:
        if bl["size_code"] != PICCO_FLASH_SIZE_CODE:
            problems.append(f"Bootloader header says {bl['size']} flash; the Picco has 16MB. Every app will "
                            f"abort with 'Detected size(16384k) smaller than the size in the binary image header'.")
        if bl.get("hash_ok") is False:
            problems.append("Bootloader SHA-256 doesn't match; the ROM will refuse it.")

    parts, md5_ok = parse_table(img)
    print("\npartition table @0x8000:" + ("" if parts else " NONE"))
    for label, t, st, off, size in parts:
        sub = (APP_SUB if t == 0 else DATA_SUB).get(st, hex(st))
        flag = "  ** beyond 16MB **" if off + size > 0x1000000 else ""
        print(f"  {label:<10} {'app' if t == 0 else 'data':<5} {sub:<9} 0x{off:07x}  size 0x{size:07x}{flag}")
    if md5_ok is not None:
        print(f"  md5 {'OK' if md5_ok else 'BAD'}")
    stock = [(l, t, st, o, s) for l, t, st, o, s in parts] == STOCK_LAYOUT
    if not parts:
        problems.append("No partition table at 0x8000.")
    elif not stock:
        problems.append("Partition table is not the stock Picco layout.")
    else:
        print("  = stock Picco layout")

    print()
    otadata = next((p for p in parts if p[1] == 1 and p[2] == 0x00), None)
    ota_parts = sorted((p for p in parts if p[1] == 0 and 0x10 <= p[2] < 0x20), key=lambda p: p[2])
    slot = selected_ota_slot(img, otadata[3], len(ota_parts)) if otadata else None
    if otadata and slot is None:
        print("  otadata selects nothing -> bootloader starts the factory app (safeboot) if present")

    for label, t, st, off, size in parts:
        if t == 0:
            print(f"app {label} ({APP_SUB.get(st)}) @0x{off:x}: {describe(parse_image(img, off))}")

    if not stock:
        stray = parse_image(img, 0x10000)
        if stray["status"] == "image":
            print(f"\n(found an app at 0x10000: {describe(stray)})")
    else:
        app = parse_image(img, 0xE0000)
        safeboot = parse_image(img, 0x20000)
        if app["status"] != "image" or app.get("hash_ok") is False:
            problems.append("No valid app at 0xE0000.")
        safeboot_ok = safeboot["status"] == "image" and safeboot.get("hash_ok") is not False
        if slot is None and safeboot_ok:
            problems.append("otadata selects no slot, so the bootloader starts safeboot (the BOOX recovery "
                            "screen) instead of the app at 0xE0000.")
        elif slot is None:
            notes.append("otadata selects no slot; the bootloader falls through to the app at 0xE0000 anyway, "
                         "but writing otadata-ota0.bin makes that explicit.")
        if safeboot_ok:
            notes.append("safeboot (BOOX recovery app) is intact. Keep it; it's the only copy.")
        else:
            notes.append("safeboot (BOOX recovery app) is gone. Not needed to run CrossPoint or inx-pro.")

    print("\n=== verdict ===")
    for p in problems:
        print(" -", p)
    for n in notes:
        print(" *", n)
    bad_bootloader = (bl["status"] != "image" or bl.get("size_code") != PICCO_FLASH_SIZE_CODE
                      or bl.get("hash_ok") is False)
    if not stock or bad_bootloader:
        print("\nCase A: wrong bootloader/partition table. Follow README step 4A, then step 5.")
    elif problems:
        print("\nCase B: layout is fine; fix only otadata and/or the app. Follow README step 4B.")
    else:
        print("\nNothing here should stop it booting. If it still won't, read the boot log (tools/bootlog.py).")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
