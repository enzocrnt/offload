# Changelog

All notable changes to offload. Versions follow [semantic versioning](https://semver.org).

## [0.1.0] - 2026-12-21

The first release: plug in an SD card and walk away.

### Backups you can trust
- Copies every photo and clip to two or more backup drives at once, reading the card only once.
- Checks every copy against the card with a BLAKE2b checksum before giving it its real name.
- Says a card is **safe to format** only when every file has enough checked copies, on different physical drives, that still exist.
- Never overwrites a different file with the same name, and stopping or pulling the card mid-copy leaves nothing half-copied.
- Remembers each card, so plugging it in again copies only new photos.
- Leaves a report on each drive listing every file, its checksum and where it went.

### Sorted for you
- Folders by year, day and shoot name, and file names from each photo's capture time and camera (EXIF), with ffprobe for videos.
- RAW + JPEG pairs and sidecar files keep matching names; photos before 4 AM count as the previous day.
- Name a shoot before plugging in the card, or rename it afterwards: the folders move on every drive.
- Works with Canon, Nikon, Sony (including `PRIVATE/M4ROOT` clips), Fujifilm, Olympus, Panasonic and GoPro cards.

### Dashboard
- A live dashboard: progress, copy speed graph, time left and a preview of each photo and clip as it's copied.
- Copy details for each drive, where each shoot was saved, recent offloads and an activity feed.
- Eject the card, open the files, and get a chime, confetti, a desktop alert and progress in the browser tab when it's done.
- Settings: add, rename, turn off or remove backup drives with a folder browser, choose how many checked copies make a card safe, and start or eject cards on their own.
- Phone alerts through the free ntfy app.

### Everywhere
- Windows, macOS and Linux, Python 3.11 or newer, no required packages.
- `python -m offload demo` to try it with a fake card, no card reader needed.
- A website with an online demo that runs in the browser: https://enzocrnt.github.io/offload/
- The dashboard only listens on `127.0.0.1` and refuses requests from other websites.

[0.1.0]: https://github.com/enzocrnt/offload/releases/tag/v0.1.0
