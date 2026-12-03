# BOOX Picco: details

Background for [the fix](../README.md): what goes wrong, how the Picco's flash is laid out, and how to do each step by hand with esptool.

## What went wrong on the first Picco

On 2026-11-29 a Picco got stuck on a "recovery" screen after an attempt to install inx-pro. BOOX's own firmware and CrossPoint both "installed successfully" afterwards, but nothing changed.

inx-pro 1.3.3's **`sticky-merged.bin`** had been flashed to it. That file is a complete factory image for a different device, the Seeed reTerminal Sticky, which has **32 MB** of flash. Written from address 0, it replaced:

- **the bootloader**, with one whose header says the chip has 32 MB of flash
- **the partition table**, with the Sticky's 32 MB layout
- **everything after it**: the settings (NVS), BOOX's `safeboot` recovery app and the stock firmware

After that, every app aborts about a second after it starts, and the Picco reboots:

```
E (949) spi_flash: Detected size(16384k) smaller than the size in the binary image header(32768k). Probe failed.
assert failed: __esp_system_init_fn_init_flash startup_funcs.c:118 (flash_ret == ESP_OK)
Rebooting...
```

App-only flashers, including BOOX's and CrossPoint's web flashers, never touch the bootloader or partition table, so they can't fix this. The cause was confirmed by comparing the Picco's flash with `sticky-merged.bin`: the bootloader, partition table, NVS area and otadata were byte-for-byte identical.

The mistake is easy to make. inx-pro's README says to use "the target's merged factory image" for a full flash. It lists `picco-recovery-merged.bin`, but no release includes it, so `sticky-merged.bin` is the only merged file there. Reported as [inx-pro issue #39](https://github.com/obijuankenobiii/inx-pro/issues/39).

## The Picco's stock flash layout

ESP32-S3, 16 MB flash, USB ID `303A:1001`.

| Name | Type | Offset | Size | What it is |
|---|---|---|---|---|
| bootloader | | `0x0` | | start-up code; its header must say 16 MB |
| partition table | | `0x8000` | | the storage map |
| nvs | data/nvs | `0x9000` | `0xC000` | settings, Wi-Fi, BOOX account |
| otadata | data/ota | `0x15000` | `0x2000` | which app to start |
| safeboot | app/factory | `0x20000` | `0xC0000` | BOOX recovery app |
| app | app/ota_0 | `0xE0000` | `0xE70000` | **the reading software goes here** |
| spiffs | data/spiffs | `0xF50000` | `0x80000` | factory test record |
| coredump | data/coredump | `0xFD0000` | `0x10000` | |

The layout comes from CrossPoint's `partitions_picco.csv` ("read from a retail unit"), and it matches a retail unit's flash exactly. inx-pro's `partitions_picco_recovery.csv` is identical.

There's **one app slot, at 0xE0000**. Firmware builds for the Picco, such as `crosspoint-*-picco.bin`, inx-pro's `picco.bin` and BOOX's Tiles downloads, are app-only images that go there.

**Rules:**

- Never write an app to `0x10000`. That's the generic ESP32 address; on a Picco it lands on top of NVS, otadata and safeboot. A PlatformIO upload of inx-pro's `picco` build (`pio run -e picco -t upload`) does this too.
- Never flash a `*-merged.bin` or factory image made for another device, such as `sticky-merged.bin`.
- Don't flash a full image made for the Picco either, unless it's a backup of the same unit. inx-pro's `picco-recovery-merged.bin` runs from `0x0` to the end of the app with blank filler in between, so it wipes NVS and safeboot and replaces BOOX's bootloader.
- Never run `erase-flash`. It wipes the bootloader, NVS and safeboot along with everything else.

## What the fix does

`fix_picco.py` reads the whole flash, then decides from it:

| It finds | It does |
|---|---|
| bootloader missing, damaged, or not for 16 MB | writes BOOX's bootloader (or the kit's generic one if BOOX's couldn't be downloaded) |
| a working bootloader but no recovery app | replaces it with BOOX's bootloader, so the unit matches stock |
| partition table isn't the stock one | writes the stock table, and clears NVS (it holds leftovers from the other layout) |
| no valid recovery app at `0x20000` | writes BOOX's recovery app |
| no valid app at `0xE0000` | asks which firmware to install |
| otadata doesn't select the app | writes `otadata-ota0.bin` |

A Picco with its recovery app intact keeps its own bootloader. Nothing outside these regions is written, and nothing is written without a "y". Before writing, it backs up the full 16 MB and checks the backup against the chip with an MD5 the chip computes. After writing, it checks each region the same way.

To reach the chip, it sends the USB-Serial-JTAG "download mode" reset (DTR/RTS) as soon as the port appears. On a Picco running BOOX's software the port only exists for about a second after power-on, before that software takes USB over; the reset goes out within a few milliseconds.

## Kit files

```
fix_picco.py                    the fix
fix-picco-windows.bat           double-click launcher for Windows
fix-picco-mac-linux.command     double-click launcher for Mac; also runs on Linux
images/
  bootloader-16MB.bin           generic ESP-IDF bootloader, 16 MB / DIO / 80 MHz   -> 0x0
  partitions-picco-stock.bin    stock partition table                              -> 0x8000
  otadata-ota0.bin              selects the app at 0xE0000                         -> 0x15000
  SHA256SUMS.txt
tools/make_layout_files.py      rebuilds the partition table and otadata images from scratch
```

`bootloader-16MB.bin` is the ESP-IDF v5.5.2 bootloader from inx-pro 1.3.3's `sticky-merged.bin`, re-stamped by esptool for 16 MB flash. It isn't BOOX's bootloader, but it starts any Picco app. The fix uses it only when BOOX's can't be downloaded.

BOOX's bootloader (`picco-stock-bootloader.bin`, 15,424 bytes, for `0x0`) and recovery app (`picco-stock-safeboot.bin`, 689,984 bytes, for `0x20000`; BOOX `nano_reader` 0.0.1+2621) are in the [`boox-stock-parts` release](https://github.com/hersh-gupta/boox-picco-recovery/releases/tag/boox-stock-parts). They come from a retail Picco received on 2026-12-02, dumped before anything was written. SHA-256:

```
1821163a9fd34bb6accb6ddfbedf1c6b0b865e23bdaa6829774051fb996c5364  picco-stock-bootloader.bin
d1f4bf867490969698472d864e98960f9c4b5fe332bab4f7d1dcc65a836ff0fa  picco-stock-safeboot.bin
```

They contain no NVS data: everything personal on a Picco (Wi-Fi, BOOX account token, Bluetooth pairing) lives in NVS. Don't copy another unit's NVS.

## Doing it by hand

You need esptool v5: `pip install esptool`, or `uvx esptool ...` with uv. Replace `COM3` with your port (`/dev/cu.usbmodem...` on Mac, `/dev/ttyACM0` on Linux). On a Picco running BOOX's software, first get it into download mode as described in [Getting off stock BOOX firmware](../README.md#getting-off-stock-boox-firmware-no-serial-port), then add `--before no-reset` to each command, and `--after no-reset` to every command except the last.

1. Back up (about 2 minutes), and keep the file:

   ```
   esptool --port COM3 --baud 921600 read-flash 0 0x1000000 backup.bin
   ```

2. See what's wrong:

   ```
   uv run fix_picco.py --check backup.bin
   ```

3. Write what it lists. For a Picco stuck after `sticky-merged.bin`:

   ```
   esptool --port COM3 write-flash 0x0 picco-stock-bootloader.bin 0x8000 images/partitions-picco-stock.bin 0x15000 images/otadata-ota0.bin 0x20000 picco-stock-safeboot.bin
   esptool --port COM3 erase-region 0x9000 0xC000
   esptool --port COM3 write-flash 0xE0000 crosspoint-2.1.0-picco.bin
   ```

   For a Picco that only lost its recovery app, the first command with just the bootloader and safeboot parts is enough.

4. To put a backup back: `esptool --port COM3 write-flash 0 backup.bin`

Over-the-air updates are off for the Picco in CrossPoint, and there's only one app slot anyway. To update firmware later, write the new app at `0xE0000` again.

## BOOX's recovery screen

BOOX's recovery screen is the `safeboot` app. Under BOOX's software, hold **Power + Up** for about 10 seconds to reach it. Other firmware, such as CrossPoint, ignores that shortcut. To reach it from other firmware, clear otadata; the bootloader then falls back to safeboot:

```
esptool --port COM3 erase-region 0x15000 0x2000
```

Safeboot keeps the USB serial port, so esptool can still reach the Picco from that screen. To start the app again:

```
esptool --port COM3 write-flash 0x15000 images/otadata-ota0.bin
```

Tested 2026-12-02 on a Picco that had BOOX's bootloader and recovery app put back from the release files. Using BOOX's web updater from that screen hasn't been tried.

## Going back to stock BOOX firmware

BOOX publishes Picco firmware at [booxtiles.com/firmware](https://www.booxtiles.com/firmware). The downloads are app-only images for `0xE0000`. The fix's option 1 installs v1.1.1 from there.

| Version | Build | Size (bytes) | MD5 |
|---|---|---|---|
| v1.1.1 | 3738 | 10,388,720 | `160a4af61ce87b52274b03d141884ca8` |
| V1.0.5 | 2959 | 9,258,096 | `3608c55b7a32a2fb5bfebbdc1af11342` |

The page gets its list from `https://en-data.boox.com/api/firmware/nano/list`. On 2026-12-01, v1.1.1 was at `https://firmware-us.boox.com/nanoreader/160a4af61ce87b52274b03d141884ca8.bin`.

## inx-pro tip: books don't show up

inx-pro's Library lists books from an index, not from a live view of the card. Open **Library** and tap **Refresh** (the circular-arrows icon next to Search) to scan the SD card. Do this again after adding books.

- **Formats scanned:** `.epub`, `.pdf`, `.txt`, `.md`, `.xtc` and `.xtch`.
- **Folders skipped:** names starting with `.`, plus folders named `sleep`, `fonts` or `dictionaries`.

## References

- inx-pro: [release 1.3.3](https://github.com/obijuankenobiii/inx-pro/releases/tag/1.3.3), [repo and partition CSVs](https://github.com/obijuankenobiii/inx-pro), [issue #39](https://github.com/obijuankenobiii/inx-pro/issues/39) (missing Picco images; the full image wipes safeboot)
- CrossPoint: [releases](https://github.com/crosspoint-reader/crosspoint-reader/releases), [`partitions_picco.csv`](https://github.com/crosspoint-reader/crosspoint-reader/blob/develop/partitions_picco.csv)
- CrossPoint [issue #4248](https://github.com/crosspoint-reader/crosspoint-reader/issues/4248) and [PR #4510](https://github.com/crosspoint-reader/crosspoint-reader/pull/4510): the Picco app goes at 0xE0000, and writing anything else destroys the BOOX bootloader, NVS and safeboot
- [esptool documentation](https://docs.espressif.com/projects/esptool/)
