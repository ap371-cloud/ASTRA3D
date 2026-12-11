<div align="center">

<img src="docs/assets/banner.svg" alt="ASTRA3D — local AI 3D studio" width="100%">

<br>

![local only](https://img.shields.io/badge/runtime-100%25_local-6f42c1?style=for-the-badge&logo=wifi&logoColor=white)
![python](https://img.shields.io/badge/python-3.10%20%E2%80%93%203.12-3776AB?style=for-the-badge&logo=python&logoColor=white)
![blender](https://img.shields.io/badge/blender-4.2%20%E2%86%92%205.2-EA7600?style=for-the-badge&logo=blender&logoColor=white)
![gpu](https://img.shields.io/badge/6%20GB%20VRAM-enough-76B900?style=for-the-badge&logo=nvidia&logoColor=white)
![license](https://img.shields.io/badge/licence-MIT-yellow?style=for-the-badge)
![tests](https://img.shields.io/badge/backend%20tests-15%20passed-2ea043?style=for-the-badge&logo=pytest&logoColor=white)

### Drop in a picture. Walk away with a mesh in Blender.

No API keys, no accounts, no upload. Just a local FastAPI backend, real model
weights, and a Blender add-on that actually talks to it.

[**Quick start**](#-quick-start) · [**Studio app**](#-studio-app) · [**What works**](#-what-actually-works) · [**Models**](#-the-models) · [**Docs**](#-documentation)

</div>

---

## 🖼 One prompt, one real mesh

<div align="center">

<img src="docs/assets/prompt.png" width="46%" alt="DreamShaper 8 output: a ceramic astronaut figurine">
<img src="docs/assets/render-text-to-3d.png" width="52%" alt="The generated mesh rendered in Blender with EEVEE">

<sub>Text prompt → DreamShaper 8 → U²-Net matting → TripoSR → UV unwrap → 1024² bake → EEVEE render.
One honest job: <b>33.15 s</b>, <b>45,414 verts</b> / <b>90,828 faces</b>, watertight, 0 validation errors.</sub>

</div>

```
  image / prompt          backend (127.0.0.1:8765)              Blender 5.2
 ┌──────────────┐        ┌───────────────────────────┐        ┌────────────────┐
 │ photo.png    │───────▶│  U²-Net  background matte │        │  import GLB    │
 │ "a sword…"   │        │  DreamShaper 8  (text)    │        │  UV + bake     │
 └──────────────┘        │  TripoSR  →  triplane     │───────▶│  validate      │
                         │  marching cubes → mesh    │  .glb  │  export 7 fmt  │
                         │  single-job GPU queue     │        │  35 operators  │
                         └───────────────────────────┘        └────────────────┘
```

## 🚀 Quick start

```powershell
git clone https://github.com/ap371-cloud/ASTRA3D.git
cd ASTRA3D
powershell -ExecutionPolicy Bypass -File .\setup.ps1     # one time, needs internet
powershell -ExecutionPolicy Bypass -File .\start.ps1     # backend on 127.0.0.1:8765
```

Then either **double-click `ASTRA3D Studio.bat`**, or install the add-on in
Blender: **Edit → Preferences → Add-ons → Install…** → pick
`blender_addon/astra3d` → enable → open the **ASTRA3D** tab in the 3D viewport.

Install weights once (Models panel, or straight over HTTP):

```powershell
curl.exe -X POST http://127.0.0.1:8765/api/models/triposr/install
curl.exe -X POST http://127.0.0.1:8765/api/models/triposr/verify
```

After that everything runs offline — offline mode is the default.

## 🖥 Studio app

A Tkinter window that hides the whole stack: **choose image → Image → 3D →
mesh opens in Blender.**

| | |
|---|---|
| **Image → 3D** | TripoSR at 128 / 256 / 320 marching-cube resolution |
| **Text → 3D** | DreamShaper 8 (steps + seed) → matting → TripoSR |
| **Automatic** | starts the backend if `:8765` is quiet, opens Blender on finish |
| **Result** | preview, `Open in Blender`, `Open folder`, `Save GLB…`, cancel |

Verified end to end through the app's own code: `image_to_3d` finished in
**6.5 s**, **73,392 verts / 146,780 faces**, preview shown, Blender hand-off
imported **272,305 verts / 90,828 faces**. Details: [`studio/README.md`](studio/README.md).

## ✅ What actually works

Every row was run on an RTX 3050 6 GB laptop and the numbers come from the logs
in [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md). If a row is not `TESTED`, it is
not claimed.

| Area | Status | Evidence |
|---|:---:|---|
| TripoSR image → 3D | ✅ TESTED | 77,716 verts / 155,428 faces, 17.1 s, watertight, 0 errors |
| Text → 3D (DreamShaper + TripoSR) | ✅ TESTED | 33.2 s total, 45,414 verts / 90,828 faces, watertight |
| U²-Net background matting | ✅ TESTED | 0.6–0.9 s, 74.9 % transparent, centre alpha 255 |
| Add-on registration — 35 operators, 5 panels | ✅ TESTED | clean register / unregister, auto-loads on relaunch |
| UV unwrap + Cycles bake | ✅ TESTED | real mesh: coverage 0.956, 1024² bake, texture embedded in GLB |
| Geometry repair, normals, decimate, LODs, booleans | ✅ TESTED | boolean 6 → 233 faces, validation 100/100 |
| Rigging + animation clips | ✅ TESTED | 22-bone IK rig, 2 IK constraints, 45 F-curves walk cycle |
| 18 PBR material presets · 20 procedural blueprints | ✅ TESTED | steel preset, humanoid 2,212 verts / 2,206 faces |
| Natural-language agent | ✅ TESTED | deterministic parse → validated plan → undo per step |
| Backend API, queue, cancel, VRAM monitor | ✅ TESTED | `pytest` **15/15**, `/openapi.json` builds |
| Facial sculpting, retopology, cloth sim, multi-view | ⛔ NOT IMPLEMENTED | says so out loud instead of faking a result |

<details>
<summary><b>Why the status column can be trusted</b></summary>

`verify` runs a real inference and writes `.verify.json` into the weight folder
(file sizes + mtimes). `GET /api/models` only reports `INSTALLED` while that
fingerprint still matches; a swapped or half-downloaded checkpoint falls back to
`INSTALLED_NOT_VERIFIED` / `PARTIAL` instead of pretending to be ready. The
DreamShaper snapshot also needs `.install_complete.json`, because a cancelled
snapshot download leaves plausible-looking files behind.

</details>

## 🧠 How the agent stays safe

The backend **never imports `bpy`**. It emits steps against an operation
contract (`agent/operations.py`); the add-on validates the same contract before
touching your scene (`core/registry.py`) and both schemas are compared at plan
time — a mismatch is reported, not ignored. Every step names its target,
destructive steps need confirmation, each step pushes an undo point, and a plan
can roll back. Prompt text has no path to shell execution.

## 📦 The models

| Model | Role | Licence | Size |
|---|---|---|---|
| [TripoSR](https://github.com/VAST-AI-Research/TripoSR) | single image → triplane → mesh | MIT | ~1.7 GB |
| [U²-Net](https://github.com/danielgatis/rembg) (via rembg) | background matting | Apache-2.0 | ~176 MB |
| [DreamShaper 8](https://huggingface.co/Lykon/DreamShaper) | optional prompt → image | CreativeML OpenRAIL++-M | ~2.0 GB |

Weights land in `%LOCALAPPDATA%\ASTRA3D\weights`, never next to the source, so
OneDrive/Dropbox never sync multi-GB binaries. Override the location with
`ASTRA3D_HOME`.

## 🖥 Hardware reality

- **Tested on:** RTX 3050 6 GB Laptop, i5-13500H, 16 GB RAM, Windows 11.
- One GPU job at a time, chunked TripoSR, models unloaded when VRAM is tight.
- **CPU-only works** — image → 3D is just slower, not unsupported.
- First generation after a cold start is slower (weights load); later ones reuse
  the resident model.

## 🗂 Repository layout

```
ASTRA3D/
├─ backend/astra3d/       FastAPI: jobs, inference runtime, models, agent planner
│  ├─ agent/              interpreter, lexicon, planner, op contract, recovery
│  ├─ api/app.py          HTTP surface (health, models, jobs, agent, logs)
│  ├─ inference/          VRAM budget, single-job GPU queue, unload
│  └─ models/             TripoSR, U²-Net, DreamShaper adapters + installer
├─ blender_addon/astra3d/ 35 operators, 5 panels, client, registries
├─ studio/                desktop app + Blender hand-off script
├─ model_registry/        model metadata, licences, pinned install specs
├─ tests/                 pytest suite + headless Blender harnesses
└─ docs/                  install, architecture, models, offline, test report
```

## 📚 Documentation

| | |
|---|---|
| [Installation](docs/INSTALLATION.md) | venv, CUDA wheels, add-on wiring |
| [Architecture](docs/ARCHITECTURE.md) | request → job → GPU → artifact |
| [Model compatibility](docs/MODEL_COMPATIBILITY.md) | VRAM budgets, resolutions |
| [Model licences](docs/MODEL_LICENSES.md) | what you may do with the weights |
| [Offline mode](docs/OFFLINE_MODE.md) | what still phones home (nothing) |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | CUDA, ports, Blender paths |
| [Test report](docs/TEST_REPORT.md) | every number, with the command that produced it |
| [Roadmap](docs/DEVELOPMENT_ROADMAP.md) | honest next steps |

## ⚖ Licence

Project code is **MIT**. Model weights keep their own licences — see
[`docs/MODEL_LICENSES.md`](docs/MODEL_LICENSES.md).

<div align="center">
<sub>Built offline-first. If it isn't in the test report, it isn't claimed.</sub>
</div>
