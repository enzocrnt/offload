<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="offload/web/brand/wordmark.svg">
    <img src="offload/web/brand/wordmark-dark.svg" alt="offload" width="300">
  </picture>
</p>

<p align="center"><b>Plug in the SD card and walk away.</b><br>
offload copies every photo and clip to two drives at once, checks each copy against the card, sorts everything into dated folders, and tells you when the card is safe to format, on your screen and on your phone.</p>

<p align="center">
  <a href="https://enzocrnt.github.io/offload/demo/"><b>Try the online demo</b></a> ·
  <a href="https://enzocrnt.github.io/offload/">Website</a> ·
  <a href="#install">Install</a>
</p>

<p align="center">
  <a href="https://github.com/enzocrnt/offload/actions/workflows/tests.yml"><img src="https://github.com/enzocrnt/offload/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <img src="https://img.shields.io/badge/Windows%20%C2%B7%20macOS%20%C2%B7%20Linux-1f2937" alt="Windows, macOS and Linux">
  <img src="https://img.shields.io/badge/license-MIT-3B6CFC" alt="MIT license">
</p>

![offload showing a card that is safe to format](docs/safe-to-format.jpg)

Every photographer has wondered, holding a card over the format button, *"did I actually back this one up?"* Pro tools for film crews answer that question, but they're paid and built for crews. offload is free and automatic, made for students and solo shooters.

## Install

You need **Python 3.11 or newer** ([python.org/downloads](https://www.python.org/downloads/); on Windows, tick *Add python.exe to PATH* in the installer). Then, in PowerShell (Windows) or Terminal (Mac):

```
python -m pip install "offload[previews] @ git+https://github.com/enzocrnt/offload"
```

That installs the latest version. For a fixed [release](https://github.com/enzocrnt/offload/releases), end the address with its tag, like `...offload@v0.1.0`. What changed in each one is in the [changelog](CHANGELOG.md).

On macOS and Linux, type `python3` instead of `python`, here and below. On Windows, `py` works too if `python` isn't found.

Prefer not to install anything? Download the ZIP from the green **Code** button, unzip it, open a terminal in that folder and use the same commands.

offload runs entirely on your computer. Your photos only leave it when you share a shoot to Google Drive, and the dashboard only listens on `127.0.0.1`, so other devices and websites can't reach it.

## Try it in 30 seconds (no card reader needed)

Just want a look? The [online demo](https://enzocrnt.github.io/offload/demo/) plays a recorded run right in your browser. To run it yourself:

```
python -m offload demo
```

This makes a fake Canon card with 24 photos (JPG + RAW) and 2 clips, plus two pretend "drives" in a `demo` folder, and opens the dashboard. Plug in the demo card and watch it copy, check and turn green. Then try **Shoot 3 more photos** (only the new ones get copied), **Pull out the card**, plugging it back in (it remembers the card is already backed up), or **Stop** in the middle of a copy. The demo never touches real cards.

![offload copying a card, with a live preview of each photo](docs/copying.jpg)

## Use it with your cards

```
python -m offload
```

The first time, offload asks where your photos should go: pick a folder (it suggests one in Pictures) and that's it. Leave the dashboard open: when a card with a `DCIM` folder is plugged in, offload copies it, checks every file, and when it's done you'll hear a chime and see **safe to format**. For extra safety, add a second backup drive (say, an external SSD) in **Settings**, and offload copies to both and waits for both.

You can also save your drives from the terminal: `python -m offload init --dest "D:\Photos" --dest "E:\Backup"` on Windows, or `python3 -m offload init --dest /Volumes/SSD/Photos --dest ~/Pictures/Backup` on a Mac.

## Use it as an app

![The offload app showing past backups on its Logs page](docs/logs.jpg)

On Windows, offload can run in its own window instead of a browser tab, with an icon to open it. Install it with the `app` extra, then make the icon:

```
python -m pip install "offload[app] @ git+https://github.com/enzocrnt/offload"
python -m offload shortcut
```

That puts an **offload** icon on your desktop and in the Start menu. No terminal window opens.

- **Closing the window hides it** by the clock, where offload keeps watching for cards. Click the icon there to bring it back, or right-click it to **Quit**. If a copy or upload is running, it asks first.
- **Start with Windows** is a switch in Settings, off by default. offload then waits by the clock when you sign in, without opening the window.
- **Only one offload runs at a time.** Opening it again brings back the window you had.

It's the same dashboard with the same settings, so you can switch between the app and `python -m offload` whenever you like.

### One file, without Python

`offload.exe` has Python inside, so nothing needs installing. There's no download yet, but you can build it on Windows from a copy of the code:

```
python -m pip install ".[app]" pyinstaller
python -m PyInstaller --noconfirm tools/offload.spec
```

The result is `dist/offload.exe`. It isn't signed, so Windows may warn about it, and Windows 11's Smart App Control can block it completely. If it does, use the icon above instead of turning that protection off.

## The dashboard

- **Live progress:** a hero that changes with each step, copy speed graph, time left, and a preview of each photo and clip as it's copied, with its camera, lens and settings.
- **Copy details:** a progress bar for each drive, the checksum check, and exactly where the shoot was saved on every drive.
- **Name the shoot** before or after copying. Renaming moves the folders on every drive.
- **Eject the card** when it's safe, **View files** in your file manager, and a list of recent offloads and everything that happened.
- **Know when it's done** without watching: progress in the browser tab, a chime and confetti, desktop alerts, and phone alerts.
- **Share to Google Drive** after a backup: see [Google Drive](#google-drive).
- **Logs:** every past offload, with where it went and any problems, and everything offload did. Search it, or show problems only.
- **Settings:** add, rename, turn off or remove backup drives with a folder browser, choose how many checked copies make a card safe, and choose whether to start and eject cards on their own.

## How it keeps your photos safe

- **Reads the card once, writes to every drive at the same time.** Cards are the slow part, so a second drive adds little time.
- **Checks every copy.** Each file is written to a temporary `.offload-part` file, flushed to disk, read back and compared with the card using a BLAKE2b checksum. Only a matching copy gets its real name, so a file with a final name is always complete and checked.
- **"Safe to format" means something.** offload keeps a ledger per card (`~/.offload/cards`). A card is only safe when *every* photo and clip on it has the required number of checked copies that still exist, on different physical drives. Two folders on the same drive count as one copy.
- **Never overwrites.** If a different file with the same name is already there, the new one is saved next to it as `_2`.
- **Stopping is safe.** Stop a copy or pull the card and nothing half-copied is left behind. Run it again and it picks up where it left off.
- **Leaves a receipt.** Each drive gets a report in `.offload/reports/` listing every file, its checksum and where it went.

## Google Drive

When a shoot is backed up, click **Share to Google Drive** (under the photo, or next to it in Recent offloads, for older shoots too). Pick what to share:

- **Smaller copies** (the default): 2048 px JPEGs that look the same on a phone, upload about 5 times faster, and leave out the location. The date and camera stay.
- **Full size:** the JPGs exactly as the camera made them.
- **Clips** and **RAW files**, if you want them.

offload makes a folder in your Drive (inside `offload`, by default), uploads, checks each file against Google's checksum, and gives you a link anyone can open: **Copy link**, show a **QR code** for friends to scan, or get it on your phone with phone alerts on. The link works while it's still uploading; photos appear as they arrive.

Uploads read from your backup drives, not the card, so you can eject the card straight away. A lost internet connection, a restart, or an unplugged backup drive only pauses the upload ("Plug in Backup SSD to keep uploading"). It carries on by itself, from the middle of the file it was on. **Pause** and **Stop** are there too. To upload after every backup without clicking, turn on **Upload after every backup** in Settings (it's off by default).

offload asks Google for the `drive.file` permission only: it can see and change the folders it makes, never the rest of your Drive. Your sign-in is kept in `~/.offload/google.json`. **Disconnect** in Settings removes it.

### Setting up the Google sign-in (once, about 5 minutes)

To sign in to Google, offload needs a key from a free Google Cloud project:

1. Go to [console.cloud.google.com](https://console.cloud.google.com/), sign in, and create a project (call it `offload`).
2. Open **APIs & Services > Library**, search for **Google Drive API**, and click **Enable**.
3. Open **Google Auth Platform** (the OAuth consent screen). Click **Get started**, name the app `offload`, pick your email, choose **External**, and finish.
4. Under **Audience**, click **Publish app**. offload only uses a basic permission, so Google doesn't need to review it. (Or leave it in testing and add your Google account as a test user: then you'll need to sign in again every 7 days.)
5. Under **Clients**, click **Create client**, choose **Desktop app**, and click **Create**.
6. Copy the **Client ID** and **Client secret** into offload's **Settings > Google Drive**, click **Save changes**, then **Connect Google Drive**.

For a desktop app, Google doesn't treat the client secret as secret, but keep your own key in your settings rather than sharing it around. You can also set `OFFLOAD_GOOGLE_CLIENT_ID` and `OFFLOAD_GOOGLE_CLIENT_SECRET` instead.

## How files are named

By default:

```
D:\Photos\2026\2026-12-21_Graduation\Photos\20261221-143005_EOS-R6_IMG_0001.CR3
          year  day + shoot name     kind   capture time + camera + original name
```

- The capture time and camera come from each file's EXIF data (JPEG, CR3, CR2, NEF, ARW, DNG, RAF, ORF, RW2…), and from ffprobe for videos.
- RAW + JPEG pairs (and sidecars like `.XMP` or Sony `.XML`) get matching names.
- Photos taken before 4 AM count as the previous day, so a late event stays in one folder.
- Change the pattern in `offload.toml` with `{date}`, `{day}`, `{shoot}`, `{camera}`, `{kind}`, `{original}`, `{seq}` and `{card}`. `{shoot}_{seq:04d}` gives `Graduation_0001.JPG`, numbered in the order the photos were taken.

## Phone alerts

Install the free [ntfy](https://ntfy.sh) app and subscribe to a hard-to-guess topic, like `offload-yourname-4821`. Enter the same topic in **Settings → Alerts** and tap **Send a test**. You'll get "EOS_DIGITAL: safe to format" when a card is done. Anyone who knows the topic name can read those alerts, so keep it hard to guess.

## Commands

| Command | What it does |
| --- | --- |
| `python -m offload` | Open the dashboard and watch for cards |
| `python -m offload app` | Open the dashboard in its own window |
| `python -m offload shortcut` | Put an icon on the desktop and in the Start menu (Windows) |
| `python -m offload demo` | Try it with a fake card (add `--app` for its own window) |
| `python -m offload run E: --shoot "Graduation"` | Offload a card from the terminal |
| `python -m offload status E:` | Is this card safe to format? Exit code 0 means yes |
| `python -m offload cards` | List cards that are plugged in |
| `python -m offload init --dest D:\Photos --dest E:\Backup` | Save your backup drives |
| `python -m offload fake-card <folder>` | Make a fake card for testing |

On a Mac or Linux, use `python3`, and the card's folder in `/Volumes` or `/media` instead of `E:`. If the `offload` command is on your PATH, `offload demo` and the rest work too.

## Develop

```
git clone https://github.com/enzocrnt/offload
cd offload
python -m offload demo
python -m unittest discover -s tests
```

The tests run on Windows, macOS and Linux for every push.

## How it's built

Plain Python with no required packages: a tiny EXIF reader, a multi-destination copier, a card watcher that checks drive letters every second (`/Volumes` on macOS, `/media` on Linux), and a local web dashboard served from `127.0.0.1` only.

| File | Job |
| --- | --- |
| `offload/cards.py` | Notices cards being plugged in and removed |
| `offload/media.py`, `exif.py` | Finds media, reads capture time and camera, pairs RAW + JPEG |
| `offload/planner.py` | Turns naming templates into folders and file names |
| `offload/copier.py` | Copies to several drives at once and checks every copy |
| `offload/ledger.py` | Remembers checked copies and decides "safe to format" |
| `offload/job.py` | Runs one offload from start to finish |
| `offload/app.py`, `server.py`, `web/` | The dashboard |
| `offload/desktop.py`, `single.py` | The app window, the icon by the clock, and only one offload at a time |
| `offload/startup.py`, `shortcut.py` | Start with Windows, and the desktop icon |

## Next up

- Folder and file naming presets in Settings, with a live preview
- Preview gallery: a shareable web gallery of the shoot, ready when the copy finishes
- Cloud copy (Cloudflare R2 / Backblaze B2) as a third destination
- Sharing to other places: Dropbox, OneDrive, iCloud
- A signed `offload.exe` to download, for people who don't have Python

## License

[MIT](LICENSE): free to use, change and share.
