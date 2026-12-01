# BOOX Picco boot-loop recovery

These are notes and tools from recovering a BOOX Picco (ESP32-S3, 16 MB flash) on 2026-11-29. It got stuck on a "recovery" screen after an attempt to install inx-pro. Re-flashing stock firmware through BOOX Tiles and installing CrossPoint both reported success, but the device still didn't start.

> Use at your own risk. Third-party firmware can void your warranty. Every step that writes to the device comes after a full backup, so you can always go back.

## Symptoms

- The screen is frozen on the last image, often a recovery or updating screen. E-ink keeps its image with no power, so a frozen screen doesn't mean anything is running.
- The PC sees the device. On Windows it shows as **USB JTAG/serial debug unit** plus **USB Serial Device (COMx)**, USB ID `303A:1001`. On macOS it's `/dev/cu.usbmodem*`.
- Flashers say they succeeded, but nothing changes.

## What was wrong

inx-pro 1.3.3's **`sticky-merged.bin`** had been flashed to the Picco. That file is a complete factory image for a different device, the Seeed reTerminal Sticky, which has **32 MB** of flash. Written from address 0, it replaced three things:

- **Bootloader:** replaced with one whose header says the chip has 32 MB of flash.
- **Partition table:** replaced with the Sticky's 32 MB layout.
- **Everything after it:** its app overwrote the Picco's settings storage (NVS), the BOOX `safeboot` recovery app and the stock firmware.

After that, every app aborts about a second after it starts, and the device reboots:

```
E (949) spi_flash: Detected size(16384k) smaller than the size in the binary image header(32768k). Probe failed.
assert failed: __esp_system_init_fn_init_flash startup_funcs.c:118 (flash_ret == ESP_OK)
Rebooting...
```

App-only flashers, including BOOX Tiles and the CrossPoint web flasher, never touch the bootloader or partition table, so they can't fix this. The cause was confirmed by comparing the device's flash dump with `sticky-merged.bin`. The bootloader, partition table, NVS area and otadata were byte-for-byte identical.

The mistake is easy to make. inx-pro's README says to use "the target's merged factory image" for a full or recovery flash. Release 1.3.3 publishes no merged image for the Picco (`picco-recovery-merged.bin` is listed in the README but not attached), so `sticky-merged.bin` is the only merged file in the release. This was reported as [inx-pro issue #39](https://github.com/obijuankenobiii/inx-pro/issues/39).

## The Picco's stock flash layout

| Name | Type | Offset | Size | Notes |
|---|---|---|---|---|
| bootloader | | `0x0` | | must say 16 MB |
| partition table | | `0x8000` | | |
| nvs | data/nvs | `0x9000` | `0xC000` | settings |
| otadata | data/ota | `0x15000` | `0x2000` | tells the bootloader which app to start |
| safeboot | app/factory | `0x20000` | `0xC0000` | BOOX recovery app |
| app | app/ota_0 | `0xE0000` | `0xE70000` | **the firmware goes here** |
| spiffs | data/spiffs | `0xF50000` | `0x80000` | |
| coredump | data/coredump | `0xFD0000` | `0x10000` | |

This layout comes from CrossPoint's `partitions_picco.csv` ("read from a retail unit"). It's identical to inx-pro's `partitions_picco_recovery.csv`.

There is **one app slot, at 0xE0000**. Picco firmware builds such as `crosspoint-*-picco.bin` and inx-pro's `picco.bin` are app-only images that go there.

**Rules:**
- Never write an app to `0x10000`. That's the generic ESP32 address, and on a Picco it lands on top of NVS, otadata and safeboot. A PlatformIO upload of inx-pro's `picco` build (`pio run -e picco -t upload`) also puts the app there and writes its own partition table.
- Never flash a `*-merged.bin` or factory image made for another device, such as `sticky-merged.bin`.
- Don't flash a full image made for the Picco either, unless it's a full backup of the same unit. inx-pro's `picco-recovery-merged.bin` is listed in its README but isn't in any release yet. It's one block running from `0x0` to the end of the app, with blank filler between the pieces. So it would:
  - wipe NVS (your settings)
  - wipe safeboot
  - replace BOOX's bootloader with a generic one

  On a unit that still has BOOX's recovery mode, that's the end of it. The "recovery" in the name means it uses BOOX's layout, not that it keeps BOOX's recovery app.
- Never run `erase-flash`. It wipes the BOOX bootloader, NVS and safeboot along with everything else.

## What's in this folder

```
README.md                      this file
tools/
  bootlog.py                   resets the device and prints its boot log (needs pyserial)
  inspect_flash.py             reads a flash dump and tells you which case you're in (read-only)
  make_layout_files.py         regenerates the two layout images below from scratch
  catch_download_mode.py       gets the chip into download mode when stock BOOX firmware holds USB
images/
  bootloader-16MB.bin          generic ESP-IDF bootloader, 16 MB / DIO / 80 MHz -> 0x0
  partitions-picco-stock.bin   stock Picco partition table                       -> 0x8000
  otadata-ota0.bin             boot selector pointing at the app at 0xE0000      -> 0x15000
  SHA256SUMS.txt
```

`bootloader-16MB.bin` is the ESP-IDF v5.5.2 bootloader from inx-pro 1.3.3's `sticky-merged.bin`, re-stamped by esptool for 16 MB flash. Its checksum and SHA-256 are valid. It is **not** BOOX's original bootloader, but it starts any Picco app. The other two images can be rebuilt with `python tools/make_layout_files.py`.

## Recovery steps

You need Python 3 and esptool v5:
- With pip: `pip install esptool pyserial`.
- With [uv](https://docs.astral.sh/uv/): `uvx esptool ...` and `uv run tools/bootlog.py ...`, no install needed.

Replace `COM3` with your port. esptool v4 uses the command name `esptool.py` and underscores (`read_flash`, `write_flash`, `erase_region`).

No buttons were needed. esptool connected over USB on its own, even while the device was boot-looping. The exception is a Picco running stock BOOX firmware, which shows no serial port at all: see [Getting off stock BOOX firmware](#getting-off-stock-boox-firmware-no-serial-port).

### 1. Read the boot log

```
python tools/bootlog.py COM3
```

If you see `Detected size(16384k) smaller than the size in the binary image header(32768k)`, you have the problem described above.

### 2. Back up the whole flash (about 3 minutes)

```
esptool --port COM3 --baud 921600 read-flash 0 0x1000000 backup.bin
```

Keep this file. It can put the device back exactly as it was. If the BOOX recovery app or settings survived, this backup is the only copy.

### 3. Inspect the backup

```
python tools/inspect_flash.py backup.bin
```

It ends with a verdict:
- **Case A:** the bootloader or partition table is wrong (the `sticky-merged.bin` situation). Go to 4A.
- **Case B:** the layout is stock, but the app is missing or otadata doesn't select it. Go to 4B.

### 4A. Case A: restore the bootloader and stock layout

```
esptool --port COM3 write-flash --flash-size 16MB 0x0 images/bootloader-16MB.bin 0x8000 images/partitions-picco-stock.bin 0x15000 images/otadata-ota0.bin
esptool --port COM3 erase-region 0x9000 0xC000
```

The second command clears NVS. In Case A it holds leftovers from the other device's image. Then go to step 5.

Leave `0x20000` (safeboot) alone. In Case A it only holds leftovers, and the bootloader never runs it while otadata points at the app.

### 4B. Case B: fix only what's broken

Leave the bootloader, NVS and safeboot untouched. If the verdict says otadata doesn't select the app, write the boot selector:

```
esptool --port COM3 write-flash 0x15000 images/otadata-ota0.bin
```

If the verdict says there's no valid app at 0xE0000, do step 5.

### 5. Install firmware at 0xE0000

Pick one:

```
esptool --port COM3 write-flash 0xE0000 crosspoint-2.1.0rc-picco.bin
esptool --port COM3 write-flash 0xE0000 picco.bin
```

The first is [CrossPoint](https://github.com/crosspoint-reader/crosspoint-reader/releases). The second is [inx-pro](https://github.com/obijuankenobiii/inx-pro/releases); use its `picco.bin`, or `picco-recovery.bin` if a release ships one. Don't use `picco-recovery-merged.bin`; see the rules under [the stock flash layout](#the-piccos-stock-flash-layout).

### 6. Check it

Run `python tools/bootlog.py COM3` again. You should now see the firmware's own log: touch, charger, `SDMMC card mounted`, `Picco panel SE0400NQW47`. The screen should redraw within a few seconds.

To update the firmware later, repeat step 5 with the new file. Over-the-air updates are off for the Picco in CrossPoint, and there's only one app slot anyway.

## Getting off stock BOOX firmware (no serial port)

The stock BOOX firmware moves the chip's USB over to its own file-transfer device. While it runs:

- Windows shows only **USB Mass Storage Device** (still USB ID `303A:1001`) and no COM port, so esptool and `bootlog.py` can't connect.
- Restarting from the device doesn't help. It's a soft reset, and USB stays with the firmware.
- BOOX's recovery mode needs the `safeboot` app, which is gone after Case A.

The chip's ROM still turns the serial port on for about a second after a real power-on, before the firmware starts. `tools/catch_download_mode.py` waits for that port and resets the chip into download mode within a few milliseconds:

1. Start it: `python tools/catch_download_mode.py COM3`. Use the port the Picco had before, or leave it out to find the port by USB ID (a little slower).
2. Unplug the USB cable and shut the Picco down fully, not to sleep. With the cable in, USB power keeps the chip running, so it never really restarts.
3. Plug the cable back in. Press power if it doesn't turn on by itself.

The chip then waits in download mode. Back up and install firmware as in steps 2 and 5, adding `--after no-reset` to every command except the last. By default esptool restarts the chip when it finishes, and the stock firmware takes USB again.

```
esptool --port COM3 --baud 921600 --after no-reset read-flash 0 0x1000000 backup.bin
esptool --port COM3 write-flash 0xE0000 crosspoint-2.1.0rc-picco.bin
```

To catch and write in one go: `python tools/catch_download_mode.py COM3 --flash crosspoint-2.1.0rc-picco.bin`.

Tested 2026-11-30 on a Picco running stock BOOX Tiles V1.1.1. The reset went out 0.05 s after the port appeared, and CrossPoint was written and booted.

## Going back to stock BOOX firmware

BOOX publishes Picco firmware at [booxtiles.com/firmware](https://www.booxtiles.com/firmware). These are **app-only** images. They restore the stock firmware, but not the `safeboot` recovery app or BOOX's bootloader.

| Version | Build | Size (bytes) | MD5 |
|---|---|---|---|
| v1.1.1 | 3738 | 10,388,720 | `160a4af61ce87b52274b03d141884ca8` |
| V1.0.5 | 2959 | 9,258,096 | `3608c55b7a32a2fb5bfebbdc1af11342` |

The page's "OTA update" mode first asks for the device's Recovery screen (Power + Up for 10+ seconds). That screen is the `safeboot` app, so after Case A it isn't there. Write the file with esptool instead:

```
esptool --port COM3 write-flash 0xE0000 picco-tiles-v1.1.1.bin
```

The page gets its version list from `https://en-data.boox.com/api/firmware/nano/list`. Each entry's `downloadUrlList` points at BOOX's firmware server; on 2026-12-01, v1.1.1 was `https://firmware-us.boox.com/nanoreader/160a4af61ce87b52274b03d141884ca8.bin`. Check the MD5 before flashing.

Stock Tiles v1.1.1 starts fine on the restored layout (tested 2026-11-30). Without safeboot it shows "Cannot enter system recovery mode" when you try Recovery. To switch back to other firmware, use [Getting off stock BOOX firmware](#getting-off-stock-boox-firmware-no-serial-port).

## What this doesn't bring back

- **BOOX's recovery app and bootloader.** In Case A, `safeboot` (0x20000–0xE0000) and BOOX's own bootloader (0x0–0x8000) are gone, and BOOX's downloads don't include them. They can only come from a full flash dump of an untouched Picco. Copying those two regions from such a dump should work, but it hasn't been tested. Don't copy another unit's NVS.
- **Settings.** NVS is wiped, so the firmware starts fresh (Wi-Fi and so on).

## inx-pro tip: books don't show up

inx-pro's Library lists books from an index, not from a live view of the card. Open **Library** and tap **Refresh** (the circular-arrows icon next to Search) to scan the SD card. Do this again after adding books.

- **Formats scanned:** `.epub`, `.pdf`, `.txt`, `.md`, `.xtc` and `.xtch`.
- **Folders skipped:** names starting with `.`, plus folders named `sleep`, `fonts` or `dictionaries`.

## References

- inx-pro: [release 1.3.3](https://github.com/obijuankenobiii/inx-pro/releases/tag/1.3.3), [repo and partition CSVs](https://github.com/obijuankenobiii/inx-pro), [issue #39](https://github.com/obijuankenobiii/inx-pro/issues/39) (missing Picco images; the full image wipes safeboot)
- CrossPoint: [releases](https://github.com/crosspoint-reader/crosspoint-reader/releases), [`partitions_picco.csv`](https://github.com/crosspoint-reader/crosspoint-reader/blob/develop/partitions_picco.csv)
- CrossPoint [issue #4248](https://github.com/crosspoint-reader/crosspoint-reader/issues/4248) and [PR #4510](https://github.com/crosspoint-reader/crosspoint-reader/pull/4510): the Picco app goes at 0xE0000, and writing anything else destroys the BOOX bootloader, NVS and safeboot
- [esptool documentation](https://docs.espressif.com/projects/esptool/)
