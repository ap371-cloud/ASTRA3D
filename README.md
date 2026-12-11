# ASTRA3D AI Studio

A fully local AI 3D creation studio: a native Blender add-on plus a Python
backend on `127.0.0.1`. It turns one reference image into a real mesh with
TripoSR, drives Blender from natural language through a registered operation
system, and finishes assets with PBR materials, geometry repair, rigging,
animation, validation and export.

No cloud inference, no paid APIs, no telemetry, no asset uploads. Network access
happens exactly once, while you install Python packages and model weights; after
that the whole thing runs offline (offline mode is on by default).

---

## What is actually working

Every row below was run on this machine and the numbers come from the test logs.
Nothing in this table is aspirational.

| Area | Status | Evidence |
|---|---|---|
| Blender add-on registration, 35 operators, 5 panels | TESTED | `tests/blender_smoke.py` registers and unregisters cleanly |
| Procedural blueprints (20 types: humanoid, sword, temple, pillar, stairs, rock, tree…) | TESTED | smoke: humanoid 2 212 verts / 2 206 faces; temple built, repaired, decimated |
| PBR material presets (18) | TESTED | smoke: steel preset applied, validation pass |
| Rigging | TESTED | smoke: 20-bone humanoid rig reusing vertex groups; deep: 22-bone IK rig, 2 IK constraints |
| Animation clips (idle/walk/run/jump/wave) | TESTED | smoke: idle 48 frames; deep: walk 45 F-curves |
| Geometry repair, normals, decimate, LODs, booleans | TESTED | smoke: LOD levels; deep: boolean 6 → 233 faces, validation 100/100 |
| Validation report (object + scene) | TESTED | smoke: object score 96/100 |
| Lighting, camera, fog, render preview | TESTED | smoke: EEVEE 256×256 preview, 85 KB |
| Export GLB/GLTF/OBJ/FBX/STL/PLY/BLEND | TESTED | smoke: each exporter writes only its own files |
| UV unwrap + Cycles texture bake | TESTED | deep: 512×512 bake in 2.44 s, pixel spread 0.98, PNG 75 383 B; real TripoSR mesh: coverage 0.9563, bake 0.24 s |
| Baked GLB with embedded texture | TESTED | deep: 170 176 B, 1 embedded image; real mesh: 22 469 476 B, 1 embedded image |
| Natural-language agent (deterministic parser → plan → execute) | TESTED | deep: 5-step plan executed live, `schema_parity.in_sync=true` |
| Backend API, job queue, cancellation, hardware monitor | TESTED | pytest 15/15; install, verify, inference and repair jobs driven through HTTP; `/openapi.json` builds |
| Blender add-on install + reconnect | TESTED | installed into 5.2 user add-ons, prefs saved, re-launch auto-loads it and `/health` answers |
| TripoSR image-to-3D | TESTED | `robot.png` at 256³: 77 716 verts / 155 428 faces, 17.11 s total, watertight, 0 validation errors; verify job `INSTALLED` in 12.91 s |
| Real AI mesh finished in Blender | TESTED | import → 88/100 → UV 0.9563 → 512² bake 0.24 s → 22.5 MB baked GLB, 9/9 checks |
| U²-Net background matting | TESTED | 0.61–0.88 s, centre alpha 255, corners 0, 74.89 % transparent |
| Text-to-3D (DreamShaper 8 → TripoSR) | TESTED | real job: 30-step image in 11.26 s → 45 414 verts / 90 828 faces in 33.15 s total, watertight, 0 errors |
| Facial sculpting, hair grooming, retopology, cloth sim, multi-view | NOT IMPLEMENTED | the interpreter says so explicitly instead of faking output |

If a feature is not marked TESTED in your own checkout, treat it as unproven.
`docs/TEST_REPORT.md` explains exactly how each number was produced and how to
reproduce it.

---

## Requirements

- Windows 10/11 (the scripts are PowerShell; the Python code is portable).
- Blender 4.2+ / 5.x — tested on 5.2.0 LTS.
- Python 3.10–3.12 for the backend venv.
- GPU with CUDA, 6 GB VRAM is enough for TripoSR at 256³ with chunking
  (tested target: RTX 3050 6 GB, ~4.7 GB free VRAM).
- ~6 GB disk for the venv + AI stack, ~2 GB for weights.

CPU-only works too: image-to-3D becomes slower, not unsupported.

## Quick start

```powershell
cd ASTRA3D
powershell -ExecutionPolicy Bypass -File .\setup.ps1     # one-time, needs internet
powershell -ExecutionPolicy Bypass -File .\start.ps1     # backend on 127.0.0.1:8765
```

Then in Blender: **Edit → Preferences → Add-ons → Install…** pick
`blender_addon/astra3d` (or zip that folder), enable it, open the **ASTRA3D**
sidebar tab. The add-on can auto-start the backend for you once the paths in its
preferences are correct.

Install the model weights from the add-on's **Models & Hardware** panel (one
time, with `ASTRA3D_OFFLINE=0`) or directly:

```powershell
curl.exe -X POST http://127.0.0.1:8765/api/models/triposr/install
curl.exe -X POST http://127.0.0.1:8765/api/models/triposr/verify
```

Verify runs one real inference and writes `.verify.json` into the model folder
(weight sizes + mtimes). `GET /api/models` reports `INSTALLED` only while those
files still match, so a re-download or a swapped checkpoint drops the model back
to `INSTALLED_NOT_VERIFIED` instead of claiming it is ready.

`docs/INSTALLATION.md` has the long version, including how to point Blender at
the backend venv.

---

## Repository layout

```
ASTRA3D/
  backend/astra3d/          FastAPI backend: jobs, inference, models, agent planner
    agent/                  interpreter, lexicon, planner, op contract, recovery, LLM bridge
    api/app.py              HTTP surface (health, models, jobs, agent, config, logs)
    geometry/                mesh inspection + repair helpers (no bpy)
    hardware/monitor.py      CPU/RAM/GPU/VRAM snapshot
    inference/runtime.py     VRAM budget, single-job GPU queue, model unloading
    jobs/                    queue, SQLite store, handlers
    models/                  adapters: TripoSR, U²-Net, DreamShaper, installer
    validation/report.py     artifact validation
  blender_addon/astra3d/    the add-on (legacy add-on and 4.2+ extension manifest)
    core/                    snapshot, materials, builders, rigging, animation,
                             validation, exporters, registry (35 ops)
    ops/                     35 bpy operators
    client.py                HTTP client + backend launcher
  model_registry/registry.json   model metadata, licences, install specs
  tests/                    backend pytest + two headless Blender harnesses
  docs/                     installation, architecture, models, offline, tests…
  setup.ps1 start.ps1 stop.ps1
```

Runtime data (venv, weights, vendor source, generated assets, SQLite, logs) lives
in `%LOCALAPPDATA%\ASTRA3D` by default, **not** next to the source, so OneDrive
never syncs multi-GB binaries. Override with the `ASTRA3D_HOME` environment
variable.

## How the agent stays safe

The backend never imports `bpy`. It emits steps against a shared operation
contract (`agent/operations.py`), the add-on validates the same contract before
touching the scene (`core/registry.py`), and the two schemas are compared at plan
time — a mismatch is reported, not ignored. Every step names its target
explicitly; destructive steps need confirmation; each step pushes an undo point
and a plan can roll back. There is no shell execution path from prompt text.

## Documentation

- [Installation](docs/INSTALLATION.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Model compatibility & hardware](docs/MODEL_COMPATIBILITY.md)
- [Model licences](docs/MODEL_LICENSES.md)
- [Offline mode](docs/OFFLINE_MODE.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Test report](docs/TEST_REPORT.md)
- [Development roadmap](docs/DEVELOPMENT_ROADMAP.md)

## Licence

Project code: MIT. Bundled/downloaded models keep their own licences — see
`docs/MODEL_LICENSES.md`. TripoSR code and weights are MIT; U²-Net weights are
Apache-2.0; DreamShaper 8 is CreativeML OpenRAIL++-M.
