# ASTRA3D Studio

A tiny desktop front end so you never have to touch a terminal or the Blender
sidebar: pick an image (or type a prompt), press one button, and the mesh opens
in Blender.

## Run it

- Double-click `ASTRA3D Studio.bat` in the project root, or the
  `ASTRA3D Studio` shortcut on the Desktop.
- It starts the local backend by itself if nothing is listening on
  `127.0.0.1:8765` (backend log: `%LOCALAPPDATA%\ASTRA3D\logs\studio_backend.log`).
- If the backend is already running (e.g. `.\start.ps1` in another window), the
  app just attaches to it.

## What it does

| Control | Behaviour |
|---|---|
| Choose image / canvas click | PNG, JPG, WebP, BMP picker with thumbnail |
| Image → 3D | TripoSR job with the selected mesh detail (128 / 256 / 320) |
| Text → 3D | DreamShaper 8 (steps + seed) → U²-Net → TripoSR |
| Cancel job | asks the backend to cancel the running job |
| Open in Blender | launches `blender.exe` with `studio/open_in_blender.py`, which imports the mesh, applies material shading and frames it |
| Open folder | opens `%LOCALAPPDATA%\ASTRA3D\generated\<job>` |
| Save GLB… | copies the produced mesh wherever you want |

Settings (header → Settings): backend URL, Blender exe path, auto-start backend,
auto-open in Blender. Stored in `%LOCALAPPDATA%\ASTRA3D\studio.json`.

## Notes

- Everything is local: the app only talks to `127.0.0.1`, the backend only talks
  to the model folders on disk. No account, no upload.
- The backend starts in **offline mode** (`ASTRA3D_OFFLINE=1`). Set the
  environment variable `ASTRA3D_ONLINE=1` before launching if you need to
  download new weights.
- First generation after a fresh backend start is slower (model load), later
  ones reuse the resident model.
- Requires the venv created by `setup.ps1`
  (`%LOCALAPPDATA%\ASTRA3D\venv`). The app itself only uses the standard library
  plus Pillow for thumbnails.
- Drag and drop works only if `tkinterdnd2` is installed; without it the file
  picker is used.
