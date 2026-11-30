#!/usr/bin/env python3
"""Regenerate the stock BOOX Picco partition table and an otadata image that boots the app slot.

Usage:
    python make_layout_files.py [out_dir]     (default: ../images)

Writes:
    partitions-picco-stock.bin  -> flash at 0x8000
    otadata-ota0.bin            -> flash at 0x15000 (selects "app" @ 0xE0000)
"""
import binascii
import hashlib
import os
import struct
import sys

# Stock Picco layout: crosspoint-reader partitions_picco.csv ("read from a retail unit"),
# identical to inx-pro partitions_picco_recovery.csv.
STOCK_LAYOUT = [  # (label, type, subtype, offset, size)
    ("nvs",      1, 0x02, 0x9000,   0xC000),
    ("otadata",  1, 0x00, 0x15000,  0x2000),
    ("safeboot", 0, 0x00, 0x20000,  0xC0000),
    ("app",      0, 0x10, 0xE0000,  0xE70000),
    ("spiffs",   1, 0x82, 0xF50000, 0x80000),
    ("coredump", 1, 0x03, 0xFD0000, 0x10000),
]

out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "images")
os.makedirs(out_dir, exist_ok=True)

# Partition table: 32-byte entries, then an MD5 entry, padded with 0xFF to 0xC00.
table = b"".join(struct.pack("<2sBBII16sI", b"\xaa\x50", t, st, off, size, label.encode(), 0)
                 for label, t, st, off, size in STOCK_LAYOUT)
table += b"\xeb\xeb" + b"\xff" * 14 + hashlib.md5(table).digest()
table += b"\xff" * (0xC00 - len(table))

# otadata: two 4 KB sectors. Sector 0 holds esp_ota_select_entry_t {seq, label[20], state, crc}
# with seq=1 -> ota_0. crc is the IDF esp_rom_crc32_le(UINT32_MAX, &seq, 4).
seq = 1
entry = struct.pack("<I20sII", seq, b"\xff" * 20, 0xFFFFFFFF,
                    binascii.crc32(struct.pack("<I", seq), 0xFFFFFFFF) & 0xFFFFFFFF)
otadata = entry + b"\xff" * (0x2000 - len(entry))

for name, data in (("partitions-picco-stock.bin", table), ("otadata-ota0.bin", otadata)):
    path = os.path.join(out_dir, name)
    with open(path, "wb") as f:
        f.write(data)
    print(f"{os.path.normpath(path)}  {len(data)} bytes  sha256 {hashlib.sha256(data).hexdigest()}")
