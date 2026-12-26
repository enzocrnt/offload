# offload as a Windows app: the plan

Branch: `feat/desktop-app`. Each round does the next unticked item, runs all the tests, tries it
for real, commits it, and adds a note at the bottom.

## Done means

- [x] 1. offload opens in its own window with the same dashboard and styling. No cmd window, no browser tab.
- [x] 2. A tray icon: closing the window hides it there and offload keeps watching for cards. Right-click has Open and Quit. Quit asks first if a copy or upload is running.
- [x] 3. The logo is the icon for the app, window, taskbar and tray.
- [x] 4. Opening it twice brings back the first window instead of starting a second offload.
- [x] 5. Google sign-in opens the normal browser, then the app shows it's connected.
- [x] 6. The layout works at small window sizes.
- [x] 7. "Start with Windows" in Settings, off by default.
- [ ] 8. PyInstaller builds offload.exe, and it opens and backs up the demo card.
- [x] 9. `python -m offload` still works in the browser, and the core still needs no extra packages.
- [x] 10. New code has tests, and the README and changelog are updated.

## Rules

- No pushing, deploying or releasing.
- Test only with a new demo folder and its own `OFFLOAD_HOME`. Never real settings, cards or photos, and never `demo/`.
- One semantic commit per feature, under Enzo's name only.
- Stop and ask if the same problem fails 3 times or a decision is needed.

## How it fits together

`offload/desktop.py` is a thin shell. It starts the same local server the browser version uses, then
shows `http://127.0.0.1:<port>/` in a window. The dashboard, the server and the copying code don't
know which one they're in.

- **pywebview** makes the window. On Windows it uses WebView2, the Edge engine that comes with Windows 11.
- **pystray** makes the tray icon.
- **PyInstaller** packs Python, the code and those packages into `offload.exe`.

## What each round taught us

**Round 1: the window.** pywebview already sends `window.open` links to the normal browser, which
helps with item 5. `pythonw` (Python without a console) starts it with no cmd window. The window's
size is saved in normal (unscaled) pixels, so it survives screen scaling. Found on the way: the
sidebar's Logs and About links have no page behind them, in the browser version too. That was there
before this branch, so it isn't fixed here.

**Round 2: the tray icon.** pywebview waits for the "closing" function, so the window has to be
hidden from another thread just after it returns. When Windows shuts down the window must really
close, or it would block the shutdown. Quitting stops the copy first and waits for its half-copied
file to be cleaned up. The app sends its own alerts from the tray, so the page's browser alerts are
off there. Testing tip: pystray makes two hidden windows and only the first one listens for clicks.

**Round 3: the icon.** `tools/make_icon.py` draws the SVG logo with Edge and saves nine sizes in
`offload.ico`. Windows groups taskbar buttons by an app ID, so without our own ID offload would sit
under Python. The test also showed that a maximized window's size was saved as its normal size, so
the window now remembers "maximized" separately.

**Round 4: one at a time.** A locked file is better than a "running" flag because the system unlocks
it even after a crash. The browser version uses the same lock, since an app and a browser copy would
both back up the same card. The app object is made only after getting the lock, or it could load an
upload list the first copy is still saving. pywebview's `on_top` changes the window from the wrong
thread and froze it, so `_raise` asks Windows directly.

**Round 5: Google sign-in.** pywebview hands `window.open` to the normal browser by itself, so the
only thing missing was the way back: once Google says yes, offload brings its window to the front.
Tested with the demo's pretend account and a real click; not tried on a real Google account from
the app. Testing tip: `webview.settings["REMOTE_DEBUGGING_PORT"]` lets a test click inside the window.

**Round 6: small windows.** The layout now changes in steps as the window narrows (CSS *media queries*:
styles that only apply below a certain width). Under 1100 px the sidebar shrinks to icons, under 860 px
the side-by-side panels stack, and under 620 px the sidebar becomes a bar across the top. The big window
looks the same as before. Checked every screen from 420 to 1280 px wide with a script that lists anything
sticking out of the page, and by eye. It also turned up an older bug: the "Save changes" bar in Settings
was stuck to the bottom of the page instead of the window, because an animation that moves an element
(and keeps its last frame) makes everything `position: fixed` inside it stick to that element.
`animation-fill-mode: backwards` fixes it. Two traps when testing: `style.css` is stored with Windows line
endings, so scripts must keep them, and asking the page for an element instead of true/false looks like
a freeze.

**Round 7: Start with Windows.** The switch writes one line to the registry's "Run" list for this user
(`offload/startup.py`), so it needs no administrator and no extra packages. That line starts offload with
`--hidden`: only the tray icon, no window. Task Manager keeps its own note when someone turns an app off
there, so the switch reads that too instead of claiming it's on. Windows starts programs from its own
folder, so the line has to find offload from anywhere: `offload/start.pyw` does that, and double-clicking
it opens the app. The switch isn't shown in the browser or in the demo. The tests and the real try-out
used a separate registry key, never the real Run list. Trap when testing: killing offload can leave
Edge's processes behind for a while, and the next test run then talks to those.

**Round 8: offload.exe (not ticked: waiting for a decision).** `tools/offload.spec` builds one 24 MB file with
Python inside. The first build was tried with Python hidden from it: it opened in its own window with no
console, and backed up the demo card with all 50 files identical on both drives. The next build, with one
unneeded package left out, was blocked by Windows' *Smart App Control*, which stops unsigned apps that
Microsoft's cloud doesn't recognise. There's no per-app exception, and rebuilding until one gets through
isn't a fix. The recipe is back to the version that was tried. Still to test on the exe: the tray, Quit
and the quiet start. Running offload with Python (`offload/start.pyw`) isn't affected.

**Round 9: a shortcut, and the browser version.** Decided: open offload through the Python that's already
installed, with a shortcut, and leave the exe unticked until it can be signed. `python -m offload shortcut`
makes the icons (`offload/shortcut.py`). The shortcut carries the same app ID as the window, so a pinned icon
and the open window share one taskbar button. Checked by opening one: own window, no console, and a second
double-click starts nothing new. The browser version was run with pywebview, pystray and Pillow blocked:
it opened the browser and backed up the demo card.

**Round 10: tests and docs.** README and changelog cover the app, the shortcut, the switch and the exe.
