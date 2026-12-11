# Development roadmap

The project was built in phases so that the repository stays runnable at every
step. A phase is "done" only when something real was executed and its result
recorded; "code exists" is not done.

Legend: **DONE** = implemented and tested on this machine · **PARTIAL** = one
leg is unproven · **NEXT** = agreed direction, not started.

## Phase 0 — machine audit (DONE)

- Windows 11 build 26300, i5-13500H (12C/16T), 15.7 GB RAM.
- RTX 3050 Laptop 6 GB, driver 621.14, ~4.7–5.1 GB free VRAM.
- 111 GB free on `C:`. Blender 5.2.0 LTS with bundled Python 3.13.
- Decision: install the backend venv **outside OneDrive** (`%LOCALAPPDATA%\ASTRA3D`)
  because the desktop folder is synced.

## Phase 1 — backend skeleton (DONE)

- FastAPI app bound to 127.0.0.1, config with env overrides, logging to
  `logs/`, SQLite job store, single-worker queue, hardware monitor.
- `setup.ps1` / `start.ps1` / `stop.ps1`.
- Evidence: `/health` with live GPU/VRAM/RAM, job rows surviving restarts,
  pytest passing.

## Phase 2 — real image-to-3D (DONE)

- TripoSR adapter: vendored source, PyMCubes shim for `torchmcubes`,
  U²-Net background removal, square framing, encoder + marching cubes, GLB
  export, normalize-to-size, artifact validation.
- U²-Net adapter owns the ONNX file and sets `U2NET_HOME`; verified with a
  synthetic disc (centre alpha 255, corners 0, 0.61 s via the job queue).
- Resumable installs with size checks and short-transfer retry.
- Verify jobs now persist a `.verify.json` stamp (weight size + mtime) so
  `GET /api/models` reports `INSTALLED` / `verified: true`, and the stamp
  invalidates itself when the weights change.
- Evidence: `robot.png` at 256³ → 77 716 verts / 155 428 faces in 17.11 s,
  watertight, 0 validation errors; TripoSR verify job 12.91 s, 9 892 verts.
- Remaining limit: single image only, dense triangle soup, no retopology.

## Phase 3 — native Blender add-on (DONE)

- 35 registered operators, 5 panels, preferences with backend auto-start, HTTP
  client that never blocks the UI, job polling via timers.
- Registration is staged and can unwind; legacy `bl_info` and 4.2+ manifest both
  present.
- Evidence: `tests/blender_smoke.py` registers, exercises and unregisters with
  27/27 checks, 0 failures.

## Phase 4 — PBR materials (DONE)

- 18 procedural PBR presets (silver, steel, gold, brass, bronze, copper,
  leather, wood, stone, fabric, skin, glass, ceramic, carbon fibre, obsidian,
  ice, lava, energy) with per-object tweaks.
- Evidence: steel preset applied in smoke run, validation pass, materials
  survive export.

## Phase 5 — geometry engine (DONE)

- Repair (merge, fill, normals), shade smooth, decimate, remesh, make LOD,
  boolean, snap to floor, set dimensions, join, duplicate, rename.
- Assembly roots stand in for child meshes so multi-part blueprints are editable
  as one asset.
- Evidence: temple built → repaired → LODs; boolean 6 → 233 faces validating
  100/100; decimate and repair through the op executor.

## Phase 6 — rigging and animation (DONE)

- 20-bone humanoid rig that reuses existing vertex groups; optional IK variant
  with 22 bones and 2 IK constraints; clips idle/walk/run/jump/wave built as
  actions with keyframes.
- Evidence: smoke (20-bone rig + 48-frame idle), deep (22 bones, 2 IK, walk clip
  with 45 F-curves).

## Phase 7 — scene generation (DONE)

- Lighting presets (cinematic/studio/sunset/night/neutral), camera framing, fog,
  render settings, EEVEE and Cycles previews.
- Environment blueprints: temple, pillar, statue, stairs, wall, tower, rock,
  tree, crate, barrel, table, chair.
- Evidence: temple scene with fog/camera/lighting rendered to an 85 KB EEVEE
  preview at 256×256.

## Phase 8 — agent (DONE for the deterministic path)

- Interpreter + lexicon → Intent (entities, materials, proportions, animation,
  lighting, style, unsupported) → planner → schema validation → add-on executor
  with undo and confirmation.
- Target resolution reports ambiguity; unsupported requests become explicit
  notes; optional local LLM bridge with schema sanitisation and fallback.
- Evidence: live 5-step plan executed in Blender with
  `schema_parity.in_sync=true`; pytest covers parser, planner, ambiguity,
  destructive confirmation and the "no fake asset" case.
- **Open:** the LLM path has never been exercised against a running local server.

## Phase 9 — surface finishing and delivery (DONE)

- UV unwrap, Cycles EMIT bake of vertex colours, baked-GLB packaging with
  embedded texture, object/scene validation, seven export formats.
- Evidence: synthetic 512² bake in 2.44 s, PNG 75 383 B, baked GLB 170 176 B;
  **real TripoSR mesh**: Smart UV coverage 0.9563, 512² bake 0.24 s, PNG
  98 038 B, baked GLB 22 469 476 B with one embedded image, validation 88/100
  before and 92/100 after the bake (`tests/blender_produced.py`, 9/9 checks).
- `requirements.lock.txt` generated from the real venv.

## Known gaps, in priority order

1. **Local LLM interpreter** — sanitisation is written; needs one real run
   against llama.cpp/Ollama to claim more than "code exists".
2. **Blender UI walkthrough** — all Blender tests are headless operator calls;
   no one has clicked through the panels with a mouse.
3. **2048² bake timing** — only 512² was measured; expect several seconds.
4. **Cancellation granularity** — cooperative checks happen between chunks and
   stages; a single long CUDA kernel cannot be interrupted.
5. **Retopology, facial rigging, hair grooming, cloth simulation, multi-view** —
   explicitly out of scope until a suitable local model fits 6 GB.

## Deliberate non-goals

- Cloud inference or paid APIs of any kind.
- Procedural output presented as model output.
- A bundled instruction-following LLM whose weights alone exceed the GPU budget.
- Claiming a feature works because the code path exists; if it was not executed,
  it says so.
