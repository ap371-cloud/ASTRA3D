# Installation

Tested on Windows 11 (25H2, build 26300) with Blender 5.2.0 LTS, Python 3.11.17
and an RTX 3050 6 GB. Anything else should still work; the numbers will differ.

## 1. Prerequisites

| Item | Notes |
|---|---|
| Windows PowerShell 5.1 | Ships with Windows. Scripts avoid `&&`. |
| Python 3.10–3.12 | `setup.ps1` uses `%APPDATA%\uv\python\...` if present, else `python` from PATH. Pass `-Python` to override. |
| Blender 4.2+ / 5.x | 5.2.0 LTS tested. Blender's bundled Python is 3.13 and is only used by the add-on, never by the backend. |
| Free disk | ~6 GB for the venv and AI stack, ~2 GB for weights, plus room for generated assets. |
| GPU | CUDA GPU recommended (RTX 3050 6 GB tested). CPU fallback exists but is slow. |

Runtime data is stored in `%LOCALAPPDATA%\ASTRA3D`:

```
%LOCALAPPDATA%\ASTRA3D\
  venv\            backend interpreter and packages
  weights\         model weights (triposr\model.ckpt, u2net\u2net.onnx, …)
  vendor\          vendored TripoSR source (no wheel exists)
  generated\       per-job outputs (mesh.glb, preview.png, prepared image)
  cache\ exports\ logs\
  astra3d.db       job history (SQLite)
  config.json      settings written by the API
```

Set `ASTRA3D_HOME` before running anything to move that root (for example to a
non-OneDrive disk with more space).

## 2. Backend setup

```powershell
cd ASTRA3D
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

What it does:

1. Creates `%LOCALAPPDATA%\ASTRA3D\venv` if missing.
2. `pip install -r requirements.txt` — FastAPI, uvicorn, pydantic, psutil, numpy,
   pillow, trimesh, scipy, huggingface-hub.
3. Unless `-SkipAI`: installs `torch` + `torchvision` from the CUDA wheel index
   (`-CudaIndex cu126` default; `cu128` also exists) and then
   `requirements-ai.txt` — transformers, diffusers, einops, omegaconf, PyMCubes,
   rembg, onnxruntime, imageio, opencv-python-headless, accelerate, safetensors.
4. Tries `xatlas` separately; its wheels are not available for every Python
   version, so a failure is only a warning.
5. Freezes the real versions into `requirements.lock.txt`.
6. Writes `config.json` with `offline=false` so the first model install can reach
   the internet. Set it back to `true` (or use offline mode in the add-on) after
   installing weights.

Useful variations:

```powershell
# backend only, no PyTorch (API/tests; no image-to-3D)
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -SkipAI

# different data root and CUDA wheel channel
$env:ASTRA3D_HOME = "D:\ASTRA3D"
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -CudaIndex cu128
```

### Manual install (if the script is not an option)

```powershell
$home = "$env:LOCALAPPDATA\ASTRA3D"
python -m venv "$home\venv"
& "$home\venv\Scripts\python.exe" -m pip install -r requirements.txt
& "$home\venv\Scripts\python.exe" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu126
& "$home\venv\Scripts\python.exe" -m pip install -r requirements-ai.txt
```

## 3. Start and stop the backend

```powershell
.\start.ps1              # 127.0.0.1:8765, offline defaults from config.json
.\start.ps1 -Offline     # force offline mode for this run
.\stop.ps1               # kills whatever listens on the port
```

`start.ps1` sets `PYTHONPATH` to `backend\`, `ASTRA3D_HOME`, `ASTRA3D_HOST`,
`ASTRA3D_PORT` and runs `python -m astra3d`. Keep the window open.

Check it:

```powershell
curl.exe http://127.0.0.1:8765/health
curl.exe http://127.0.0.1:8765/api/hardware?full=true
```

`/health` is unversioned on purpose — it stays stable for external probes. All
other routes live under `/api`.

## 4. Install the Blender add-on

### Blender 4.2+ extension (recommended)

Zip the `blender_addon/astra3d` folder (the folder itself, not its parent) and
install it via **Edit → Preferences → Get Extensions → Install from Disk…**, or:

```powershell
& "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe" --command extension install-file -r user_default -e "C:\path\astra3d.zip"
```

### Legacy add-on

Copy `blender_addon/astra3d` into your Blender scripts add-ons folder and enable
**ASTRA3D AI Studio** in Preferences → Add-ons. The same module works both ways;
`bl_info` and `blender_manifest.toml` are both present.

### Add-on preferences

| Field | What to put |
|---|---|
| Backend URL | `http://127.0.0.1:8765` |
| Auto-start backend | on — launches the venv Python when Blender connects and nothing answers |
| Backend Python | `%LOCALAPPDATA%\ASTRA3D\venv\Scripts\python.exe` (auto-detected) |
| ASTRA3D Project Directory | the folder containing `backend\` and `model_registry\` (auto-detected from the add-on path or cwd) |
| Offline mode | on after weights are installed; off only for model downloads |
| Confirm destructive agent steps | keep on |

If auto-detect shows red checks in the preferences panel, set the two paths by
hand — they are the only machine-specific values.

## 5. Install model weights (one time, internet)

The backend must be running with `offline=false`. From the add-on's **Models &
Hardware** panel press *Install* on TripoSR, or through HTTP:

```powershell
curl.exe -X POST http://127.0.0.1:8765/api/models/triposr/install
curl.exe -X POST http://127.0.0.1:8765/api/models/u2net/install
```

Both return a job dict; poll it:

```powershell
curl.exe http://127.0.0.1:8765/api/jobs/<job_id>
```

Downloads are resumable: bytes go to `*.part`, a `Range` request continues an
interrupted transfer, and a completed `.part` whose size matches the registry is
renamed without re-downloading.

TripoSR also needs its source, which is vendored from GitHub on first load
(`codeload.github.com`, zip, no git required) into
`%LOCALAPPDATA%\ASTRA3D\vendor\TripoSR`. The repository ships no wheel; its
only compiled dependency, `torchmcubes`, is replaced by a PyMCubes shim.

Then verify with real inference (not a mock):

```powershell
curl.exe -X POST http://127.0.0.1:8765/api/models/triposr/verify
curl.exe -X POST http://127.0.0.1:8765/api/models/u2net/verify
```

The TripoSR verify job loads the weights, runs a synthetic sphere through the
encoder, extracts a surface and writes a GLB. If it returns a non-empty mesh, the
whole inference chain works on your machine.

## 6. First asset

1. Open the **ASTRA3D** tab in the 3D Viewport sidebar.
2. **Create & Edit → Image reference**, pick a photo, press *Image → 3D*.
3. Job runs on the backend; the add-on polls it. When it finishes, *Import
   Artifact* pulls the GLB into the scene with a target size.
4. To finish the surface: *UV unwrap* → *Bake vertex colours* (Cycles bake, CPU
   retry on GPU failure) → material tweaks → *Validate* → *Export*.

Or skip the image and describe the asset:

```
build a small ruined stone temple with columns and stairs, foggy mood
create a knight character with rig and idle animation
```

Press *Plan*, read the steps, then *Execute*. Destructive steps ask first.

## 7. Upgrading / uninstalling

- Upgrading the backend: `pip install -r requirements.txt -r requirements-ai.txt`
  again inside the venv (or re-run `setup.ps1`); the lock file records what was
  tested.
- Uninstalling: disable the add-on, then delete `%LOCALAPPDATA%\ASTRA3D`.
  Nothing is written to the registry or outside that folder.
