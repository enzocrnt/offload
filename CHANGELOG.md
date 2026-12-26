# Changelog

All notable changes to offload. Versions follow [semantic versioning](https://semver.org).

## [Unreleased]

### Changed
- One backup folder is now the default: a card is safe to format once every file has one checked copy. Adding a second drive in Settings asks for two copies, and removing it goes back to one. The demo still copies to two drives.

### Added
- **offload as an app** (Windows): its own window instead of a browser tab, with the offload icon and no terminal. Install the `app` extra, then `python -m offload shortcut` puts an icon on the desktop and in the Start menu.
- An icon by the clock: closing the window keeps offload watching for cards, with an alert when one is safe to format. Quit asks first if a copy or upload is running.
- **Start with Windows** in Settings, off by default.
- Only one offload runs at a time: opening it again brings back the first one.
- **Logs page:** past offloads by day, with each drive, speed and any problems, plus the full activity feed. Search it, or show problems only.
- **About page:** version, what's switched on, where offload keeps its files, and links. "Copy details" is for bug reports and leaves out your folders.
- The dashboard works in small windows, down to 420 pixels wide.
- A PyInstaller recipe that builds a one-file `offload.exe`. It isn't signed yet, so Windows can block it.
- **Share to Google Drive.** After a backup, one click uploads the shoot to a new Drive folder and gives you a link: copy it, show it as a QR code, or get it on your phone. Works for older shoots from Recent offloads too.
- Smaller copies for sharing by default: 2048 px, about 5 times faster to upload, without the location. Full size, clips and RAW are options, and your choices are remembered.
- Uploads survive a lost internet connection, a restart, or an unplugged backup drive: they wait, then carry on from the middle of the file. Every uploaded file is checked against Google's checksum. Pause and Stop are there too.
- Optional upload after every backup (off by default), and a Google Drive section in Settings. offload only gets the `drive.file` permission, so it can't see the rest of your Drive.
- Phone alerts can now open a link when tapped.
- The first time offload runs, a pop-up asks where photos should go, suggesting a folder in Pictures. It doesn't come back once a folder is saved, and a card that was waiting starts copying right away.
- The Save bar in Settings turns green and says "Settings saved." when saving works.

### Fixed
- Logs and About in the sidebar led nowhere.
- The page could open empty when the computer was busy. offload now lets more requests wait, and the page tries again if a file is missing.
- The "Save changes" bar in Settings was at the bottom of the page instead of the window, so it was easy to miss.
- A backup's history is saved before it says it's finished, so closing offload right away can't lose it.
- The README said how files are named and how phone alerts work twice, once out of date.
- A card that missed one check (Windows still reading it, or a reader hiccup) was treated as pulled out and plugged in again, over and over. It now has to be missing for three checks in a row.
- The same message showing several times in the corner now shows once with a count, like "card plugged in (×4)".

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

[Unreleased]: https://github.com/enzocrnt/offload/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/enzocrnt/offload/releases/tag/v0.1.0
