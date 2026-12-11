# Troubleshooting

Everything below is a failure that actually happened on the target machine, with
the cause and the fix. Start with `/api/logs` and the job's `error` field — the
backend reports exceptions verbatim instead of swallowing them.

```powershell
curl.exe http://127.0.0.1:8765/health
curl.exe "http://127.0.0.1:8765/api/jobs?limit=10"
curl.exe "http://127.0.0.1:8765/api/logs?lines=120"
```

## Backend

### `curl.exe` works but `Invoke-WebRequest` / `Invoke-RestMethod` fail

On this setup PowerShell 5.1 returns "NonInteractive mode" errors for the
cmdlets. Use `curl.exe` (ships with Windows 10+) or `System.Net.Http.HttpClient`.
The scripts in `tests/` use `curl.exe`.

### Port 8765 already in use

```powershell
.\stop.ps1
# or: Get-NetTCPConnection -LocalPort 8765 -State Listen | Select OwningProcess
```

A stale backend from an earlier session is the usual cause. `start.ps1 -Port 8766`
plus the add-on's Backend URL field moves everything if you need two copies.

### Jobs stuck in `QUEUED`

The queue has exactly **one** worker on purpose. A long model download blocks
everything else, including verify jobs. Poll `GET /api/jobs` and wait, or cancel:

```powershell
curl.exe -X POST http://127.0.0.1:8765/api/jobs/<job_id>/cancel
```

After a backend restart, jobs that were running are marked `FAILED` with
`backend restarted while job was running` — they are not silently resumed.

### `Not Found` on `/api/health`

The health probe lives at `/health`, not `/api/health`.

### Settings changes do not apply

Environment variables beat `config.json`: `ASTRA3D_OFFLINE`, `ASTRA3D_HOST`,
`ASTRA3D_PORT`, `ASTRA3D_HOME`. Restart the backend after editing.

## Model downloads

### `size mismatch, got X bytes, registry expects Y`

The connection closed early. The `.part` file is kept; resubmit the install and
the `Range` request resumes it:

```powershell
curl.exe -X POST http://127.0.0.1:8765/api/models/triposr/install
```

Current builds detect a short transfer, log `connection closed at X/Y bytes,
resuming`, and retry up to 8 times inside one job. Older builds raised the size
size mismatch at 80% of a 1.6 GB file — if you see that, just resubmit.

### `HTTP Error 416: Range Not Satisfiable`

A `.part` file is already exactly the expected size; the server refuses to resume
past the end. Current code treats this as "complete" and renames it. If you are
on an older build: rename or delete the `.part`, or resubmit the install.

### `PARTIAL` status with the file present

Status compares actual bytes to `expect_bytes` in `model_registry/registry.json`.
A truncated file is `PARTIAL`, never `INSTALLED`. Re-run the install to resume.

### `torchmcubes` import error

TripoSR imports `torchmcubes`, which has no Windows wheel. ASTRA3D ships a shim
(`backend/astra3d/models/_shims/torchmcubes.py`) that forwards to PyMCubes
(`import mcubes`). If you still see the error:

```powershell
& "$env:LOCALAPPDATA\ASTRA3D\venv\Scripts\python.exe" -m pip install PyMCubes
```

and make sure the backend was restarted so `_wire_import_path()` runs again.

### rembg tries to download a model on its own

It should not: `U2NET_HOME` points at
`%LOCALAPPDATA%\ASTRA3D\weights\u2net` and the adapter verifies the file
first. If rembg still fetches, the `u2net` entry is missing or the environment
variable was overwritten by another app in the same shell.

## Inference

### `VramBudgetExceeded`

```
only 3120 MB VRAM free, triposr needs roughly 3800 MB
```

Close GPU-heavy apps (browser hardware acceleration, games, a heavy Blender
viewport), call `POST /api/runtime/unload`, then lower
`triposr_marching_resolution` (256 → 192 → 128) or `triposr_chunk_size`
(8192 → 4096). The runtime refuses to start rather than OOM mid-job.

### CUDA OOM during surface extraction

Marching cubes is the spike. Lower the resolution first; chunk size only changes
the query batch. If it persists, another process grabbed VRAM between `prepare()`
and the run.

### Runs on CPU unexpectedly

`/api/runtime` shows `device`. Causes: no NVIDIA driver, a torch build without
CUDA (install from the `whl/cu126` index), or `gpu_device` set to `cpu`.

## Blender add-on

### Add-on fails to enable / partial registration

Registration is staged and unwound on error, so you usually get one clean
traceback. Check the Blender Python Console. Common causes: running a legacy
`__init__.py` copy alongside an installed extension (remove one), or a version
older than 4.2.

### `EnumProperty(default=...)` error when setting quality/settings

Blender 5.2 rejects a string default on an enum whose `items` is a callable. The
shipped `props.py` uses a static list; update the add-on if you see this.

### Cycles is missing from the engine enum

Cycles registers dynamically. `bl_rna...enum_items` does not list it in
background mode even when the engine works. The exporter assigns
`scene.render.engine = "CYCLES"` and verifies it stuck instead of trusting the
enum. Do not gate your own code on that list.

### Bake fails on the GPU

The bake operator retries on CPU automatically. CPU bakes of a 2048² map on a
laptop take a while; drop `texture_size` to 1024/512 while iterating.

### Scaled imports come out the wrong size

glTF import creates a helper icosphere in the `glTF_not_exported` collection and
binds it as every bone's custom shape. It is excluded from sizing and asset
lists. `import_mesh_file` measures the real world AABB from vertices, because
`obj.dimensions`/`bound_box` are inflated after rotation.

### Agent plan says `executable: false`

Read `schema_problems` and `questions`. Typical reasons: ambiguous target (the
scene has two objects the prompt could mean), an operation the backend expects an
installed model for, or a schema mismatch between add-on and backend. Running a
plan with `schema_parity.in_sync=false` is refused by design.

### A prompt is answered with "not implemented"

That is the honest path. Facial rigging, hair grooming, retopology, cloth sim and
multi-view are in `UNSUPPORTED` with a reason string. The planner will not fake
geometry for them.

## Environment

### OneDrive locks or syncs gigabytes

Keep the runtime root out of OneDrive (the default
`%LOCALAPPDATA%\ASTRA3D` does that). If you moved it to a synced folder, set
`ASTRA3D_HOME` somewhere else and move `weights/` and `venv/` with it.

### `python` on PATH is the wrong interpreter

Use the venv explicitly:

```powershell
& "$env:LOCALAPPDATA\ASTRA3D\venv\Scripts\python.exe" -c "import torch; print(torch.__version__)"
```

pytest must run with the venv Python and `PYTHONPATH` pointing at `backend\`.

### Antivirus blocks the venv or a download

Active third-party AV can quarantine large `.pth`/`.dll` files. Add
`%LOCALAPPDATA%\ASTRA3D` to the exclusion list if installs fail with
permission errors. Verify one file at a time rather than disabling protection.

### `xatlas` fails to install

Its wheels do not exist for every Python version. It is optional; TripoSR runs
without it. `setup.ps1` treats it as a warning.
