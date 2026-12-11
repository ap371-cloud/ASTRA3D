# Offline mode

ASTRA3D is designed to run with the network cable unplugged. Offline mode is a
hard switch in the backend settings that refuses any network operation except a
model install you explicitly asked for while the switch is off.

## Defaults

| Where | Value |
|---|---|
| `Settings.offline` (`backend/astra3d/config.py`) | `True` |
| `setup.ps1` writes `config.json` with `offline: false` | so the first install can download |
| Add-on preference "Offline mode" | `True` |
| `start.ps1 -Offline` | forces `ASTRA3D_OFFLINE=1` for that run |

Set it explicitly when you want to change it:

```powershell
$env:ASTRA3D_OFFLINE = "0"    # allow model installation (one-time)
$env:ASTRA3D_OFFLINE = "1"    # strictly local
```

or edit `%LOCALAPPDATA%\ASTRA3D\config.json`:

```json
{ "offline": true, "host": "127.0.0.1", "port": 8765 }
```

`GET /health` returns the live value, and `GET /api/config` shows it too.

## What actually touches the network

Only three things, ever:

1. **Model installation** (`POST /api/models/{id}/install`), and only when
   `offline=false`. Hosts: `huggingface.co` (weights + configs),
   `codeload.github.com` (TripoSR source zip), `github.com` (U²-Net release
   asset). The exact URLs are in `model_registry/registry.json`.
2. **Python package installation** (`setup.ps1` / pip). One-time, outside the app.
3. **An optional local LLM**, if *you* set `ASTRA3D_LLM_URL`. The default value
   does not exist, so no call is made. If you point it at a machine on your LAN,
   that traffic is yours to account for — it is the only path in the codebase
   that can leave 127.0.0.1 during normal use.

Everything else is local: inference, planning, validation, exports, logs,
SQLite. There is no telemetry, no crash reporting, no update check, no analytics,
no asset upload. The add-on talks only to the backend URL in preferences.

## First-run sequence (needs internet once)

```powershell
cd ASTRA3D
.\setup.ps1                                  # pip: backend + AI stack
$env:ASTRA3D_OFFLINE = "0"; .\start.ps1      # backend with network allowed
curl.exe -X POST http://127.0.0.1:8765/api/models/triposr/install
curl.exe -X POST http://127.0.0.1:8765/api/models/u2net/install
```

Both jobs download to `*.part`, resume after connection drops, and only rename
the file once the byte count matches the registry. When they finish:

```powershell
.\stop.ps1
.\start.ps1          # offline again, no env override needed
```

The TripoSR source zip is fetched lazily on first model load, which is the first
`verify` or `image_to_3D` run. Do that verify once while still online; afterwards
nothing downloads.

## Verifying you are really offline

1. `curl.exe http://127.0.0.1:8765/health` → `"offline": true`.
2. Unplug the network / disable Wi-Fi.
3. Run `image_to_3D` and an agent plan/execute.

If a model file is missing, the job fails immediately with a message naming the
missing path and telling you to install it, e.g.:

```
u2net.onnx is missing. Install the 'u2net' model from the Model Manager
(one-time 176 MB download) before running image-to-3D.
```

That is a deliberate failure, not a silent fallback to a fake result.

## Air-gapped machines

Copy the data folder instead of downloading:

```
%LOCALAPPDATA%\ASTRA3D\weights\triposr\model.ckpt + config.yaml
%LOCALAPPDATA%\ASTRA3D\weights\u2net\u2net.onnx
%LOCALAPPDATA%\ASTRA3D\vendor\TripoSR\            (or let first run unzip if online once)
```

The install step detects present files by size and marks them `INSTALLED`; no
network is required once the bytes are there. If you prefer a different root,
set `ASTRA3D_HOME` on both machines to the same relative layout.

## What offline mode does *not* block

- Reading and writing local files (the add-on needs your images and exports).
- Binding the backend to 127.0.0.1 on the configured port.
- The optional LLM endpoint you configure yourself (documented above).

If you need a guarantee stronger than a config flag, run the whole thing in a
firewall-restricted session; the code makes no hidden calls, so you will not see
unexpected connections.
