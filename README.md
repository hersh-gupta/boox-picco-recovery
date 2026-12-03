# Fix a BOOX Picco

A simple fix for a BOOX Picco e-reader that:

- is stuck on a frozen screen, or keeps restarting, after installing other firmware (for example inx-pro's `sticky-merged.bin`), or
- says **"Cannot enter system recovery mode"** when you hold Power + Up.

It works on Windows, Mac and Linux. It backs up your Picco before doing anything, tells you what it found, and changes only what's broken, and only after you say yes.

> Use at your own risk. Changing your e-reader's software can void its warranty. The backup the fix makes can always put your Picco back exactly as it was.

## How to fix your Picco

1. **Download this kit.** At the top of this page, click the green **Code** button, then **Download ZIP**. Unzip it.
2. **Plug your Picco into your computer** with a USB cable. Some cables only charge; if nothing happens, try another one.
3. **Start the fix:**
   - **Windows:** double-click **`fix-picco-windows.bat`**.
   - **Mac:** double-click **`fix-picco-mac-linux.command`**. If macOS says it can't open it, right-click the file, choose **Open**, then click **Open** again.
   - **Linux:** open a terminal in the kit's folder and run `./fix-picco-mac-linux.command`

   The first time, it offers to install **uv**, a small free tool that sets up everything else the fix needs. Type `y` and press Enter.
4. **Follow what it says.** It will:
   1. find your Picco (if it can't, it tells you what to do),
   2. back up everything on the Picco (about 2 minutes),
   3. show you what's wrong and what it will change,
   4. wait for you to type `y`,
   5. fix it, check the result, and restart the Picco.

If your Picco has no working reading software left, the fix asks which one to install:

- **1** installs BOOX's own software (Tiles v1.1.1), downloaded straight from BOOX.
- **2** uses a firmware file you already have, such as [CrossPoint](https://github.com/crosspoint-reader/crosspoint-reader/releases) (`crosspoint-...-picco.bin`). Drag the file into the window when it asks.

### Keep your backup

The backup is saved in the kit's `backups` folder. To put your Picco back exactly as it was before the fix, run this in a terminal in the kit's folder:

```
uv run fix_picco.py --restore backups/<your backup file>.bin
```

## Getting off stock BOOX firmware (no serial port)

BOOX's own software hides the Picco from your computer's flashing tools, so the fix can't see it while that software is running. That's fine. When the fix says it can't see your Picco:

1. Unplug the USB cable.
2. Turn the Picco fully off (hold the power button), not just to sleep.
3. Plug the cable back in. Press power if it doesn't turn on by itself.

For about a second after it turns on, the Picco is visible to the computer. The fix catches it in that second. If it says "Missed it", do the three steps again.

## If something goes wrong

| The fix says | What to do |
|---|---|
| Can't see it yet | Do the three steps just above. Make sure the cable carries data. |
| Plugged in but not answering | The Picco is asleep. Press its power button. If that doesn't help, do the three steps above. |
| Missed it | Do the three steps above again. |
| More than one Picco is plugged in | Unplug the others. |
| Linux won't let the script open the port | Run the command it shows, then log out and back in. |
| Couldn't download... | Check your internet connection. Without it, the fix still repairs your Picco, but BOOX's recovery screen won't come back. Run it again later to add it. |

If a step fails partway, your backup is safe. The fix prints the exact command to put your Picco back.

## What the fix downloads

- **From this kit's [release](https://github.com/hersh-gupta/boox-picco-recovery/releases/tag/boox-stock-parts):** BOOX's start-up code and recovery app, copied from an untouched Picco. That Picco's settings were removed first, so there's no Wi-Fi or account data. Each file is checked against a fixed checksum.
- **From BOOX's own server,** only if you choose BOOX's software: Tiles v1.1.1, checked against BOOX's published MD5.
- **uv** fetches Python and [esptool](https://github.com/espressif/esptool), Espressif's official tool for these chips, the first time it runs.

## Running it by hand

If you'd rather type commands, open a terminal in the kit's folder and run:

```
uv run fix_picco.py
```

Without uv, install Python 3, then run `pip install esptool pyserial` and `python fix_picco.py`.

Other options:

```
uv run fix_picco.py --app crosspoint-2.1.0-picco.bin   also install this firmware
uv run fix_picco.py --restore backups/<file>.bin       put a backup back
uv run fix_picco.py --check backups/<file>.bin         check a backup file; no Picco needed
uv run fix_picco.py --port COM4                        pick a Picco when several are plugged in
```

## What's been tested

- **Bringing back BOOX's recovery screen** on a Picco that had lost it, then going back to CrossPoint: tested on Windows, 2026-12-02. CrossPoint kept working.
- **Catching a Picco running BOOX's own software:** tested on Windows, 2026-11-30 and 2026-12-02.
- **A Picco stuck restarting after `sticky-merged.bin`:** the fix finds the right repair when it checks a backup taken from one. The same repair was done by hand on 2026-11-29, but this script hasn't yet been run end to end on a stuck Picco.
- **Mac and Linux:** the fix is written for them, but hasn't been tried on them yet.

If you try it, please [open an issue](https://github.com/hersh-gupta/boox-picco-recovery/issues) and say how it went.

## More details

What went wrong, the Picco's storage layout, and how to do every step by hand with esptool are in [docs/DETAILS.md](docs/DETAILS.md).
