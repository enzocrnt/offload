# offload

**Plug in the SD card and walk away.** offload copies every photo and clip to two drives at once, checks each copy against the card, sorts everything into dated folders, and tells you when the card is safe to format, on your screen and on your phone.

![offload showing a card that is safe to format](docs/safe-to-format.jpg)

Every photographer has wondered, holding a card over the format button, *"did I actually back this one up?"* Pro tools for film crews answer that question, but they're paid and built for crews. offload is free and automatic, made for students and solo shooters.

## Try it in 30 seconds (no card reader needed)

```powershell
python -m offload demo
```

This makes a fake Canon card with 24 photos (JPG + RAW) and 2 clips, plus two "drives" in a `demo` folder, and opens the dashboard. Click **Plug in the demo card** and watch it copy, check and turn green. Then try **Shoot 3 more photos** (it copies only the new ones), **Eject card**, plugging it back in (it remembers the card is already backed up), or **Stop** in the middle of a copy.

Needs Python 3.11+. Optional: Pillow makes the demo photos real images, and ffmpeg makes real demo clips and reads the dates of video files.

## Use it with real cards

```powershell
python -m offload init --dest "D:\Photos" --dest "E:\Backup"
```

```powershell
python -m offload
```

Leave the dashboard open. When a card with a `DCIM` folder is plugged in, offload starts on its own. You can change drives, naming and alerts in **Settings**.

## How it keeps your photos safe

- **Reads the card once, writes to every drive at the same time.** Cards are the slow part, so a second drive adds little time.
- **Checks every copy.** Each file is written to a temporary `.offload-part` file, flushed to disk, read back and compared with the card using a BLAKE2b checksum. Only a matching copy gets its real name, so a file with a final name is always complete and checked.
- **"Safe to format" means something.** offload keeps a ledger per card (`~/.offload/cards`). A card is only safe when *every* photo and clip on it has the required number of checked copies that still exist, on different physical drives. Two folders on the same drive count as one copy.
- **Never overwrites.** If a different file with the same name is already there, the new one is saved next to it as `_2`.
- **Stopping is safe.** Stop a copy or pull the card and nothing half-copied is left behind. Run it again and it picks up where it left off.
- **Leaves a receipt.** Each drive gets a report in `.offload/reports/` listing every file, its checksum and where it went.

## How files are named

By default:

```
D:\Photos\2026\2026-12-21_Graduation\Photos\20261221-143005_EOS-R6_IMG_0001.CR3
          year  day + shoot name     kind   capture time + camera + original name
```

- The capture time and camera come from each file's EXIF data (JPEG, CR3, CR2, NEF, ARW, DNG, RAF, ORF, RW2…), and from ffprobe for videos.
- RAW + JPEG pairs (and sidecars like `.XMP` or Sony `.XML`) get matching names.
- Photos taken before 4 AM count as the previous day, so a late event stays in one folder.
- Change the pattern in Settings with `{date}`, `{day}`, `{shoot}`, `{camera}`, `{kind}`, `{original}`, `{seq}` and `{card}`. `{shoot}_{seq:04d}` gives `Graduation_0001.JPG`, numbered in the order the photos were taken.

## Phone alerts

Install the free [ntfy](https://ntfy.sh) app and subscribe to a hard-to-guess topic, like `offload-yourname-4821`. Enter the same topic in Settings and tap **Send a test**. You'll get "EOS_DIGITAL: safe to format" when a card is done. The dashboard can also show desktop alerts.

## Commands

| Command | What it does |
| --- | --- |
| `python -m offload` | Open the dashboard and watch for cards |
| `python -m offload demo` | Try it with a fake card |
| `python -m offload run E: --shoot "Graduation"` | Offload a card from the terminal |
| `python -m offload status E:` | Is this card safe to format? Exit code 0 means yes |
| `python -m offload cards` | List cards that are plugged in |
| `python -m offload init --dest D:\Photos --dest E:\Backup` | Save your backup drives |
| `python -m offload fake-card <folder>` | Make a fake card for testing |

## Run the tests

```powershell
python -m unittest discover -s tests -t .
```

## How it's built

Plain Python with no required packages: a tiny EXIF reader, a multi-destination copier, a card watcher that checks drive letters every second (`/Volumes` on macOS), and a local web dashboard served from `127.0.0.1` only.

| File | Job |
| --- | --- |
| `offload/cards.py` | Notices cards being plugged in and removed |
| `offload/media.py`, `exif.py` | Finds media, reads capture time and camera, pairs RAW + JPEG |
| `offload/planner.py` | Turns naming templates into folders and file names |
| `offload/copier.py` | Copies to several drives at once and checks every copy |
| `offload/ledger.py` | Remembers checked copies and decides "safe to format" |
| `offload/job.py` | Runs one offload from start to finish |
| `offload/app.py`, `server.py`, `web/` | The dashboard |

## Next up

- Preview gallery: a shareable web gallery of the shoot, ready when the copy finishes
- cardtag: a QR sticker per card. Scan it to see what's on the card and whether it's safe to format
- Camera Wrapped: favorite lens, focal length and busiest hour, read from EXIF
- Cloud copy (Cloudflare R2 / Backblaze B2) as a third destination
- A desktop window and a one-file `.exe`
