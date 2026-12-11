# Architecture

Two processes, one machine, no cloud:

```
Blender (add-on, bpy)                 Local backend (FastAPI, no bpy)
┌───────────────────────────┐        ┌────────────────────────────────────┐
│ panels.py  → 35 operators │  HTTP  │ api/app.py                         │
│        │                  │ ─────► │   jobs/queue.py  (1 worker)        │
│        ▼                  │        │     handlers: image_to_3d,         │
│ client.py (urllib)        │ ◄───── │       text_to_3d, model_install,   │
│        │                  │  JSON  │       model_verify, mesh_*, unload │
│        ▼                  │        │   models/  TripoSR, U²-Net, SD1.5  │
│ core/registry.py          │        │   inference/runtime.py  (VRAM)     │
│  validates + executes     │        │   agent/  parse → plan             │
│  each operation step      │        │   geometry/, validation/, hardware/│
└───────────────────────────┘        └────────────────────────────────────┘
        ▲                                        │
        └──────────── shared op contract ────────┘
              agent/operations.py (schema)
              add-on core/registry.py (executor)
```

The backend never imports `bpy`; the add-on never imports `torch`. That split is
deliberate: Blender stays responsive, a crashed inference run cannot take the
scene down, and the planner is testable without launching Blender.

## Backend

### API surface (`api/app.py`)

| Route | Purpose |
|---|---|
| `GET /health` | process status, uptime, hardware summary, job kinds |
| `GET /api/hardware?full=true` | CPU/RAM/disk/GPU/VRAM; `full` also imports torch and reports CUDA |
| `GET /api/runtime`, `POST /api/runtime/unload` | residency and explicit unloading |
| `GET /api/models`, `GET /api/models/{id}` | registry view with status, licences, VRAM |
| `POST /api/models/{id}/install`, `/verify` | returns a job dict directly |
| `POST /api/jobs`, `GET /api/jobs`, `GET /api/jobs/{id}` | submit / list / poll |
| `POST /api/jobs/{id}/cancel` | cooperative cancellation at chunk boundaries |
| `GET /api/jobs/{id}/artifact?name=mesh` | file download constrained to the job output dir |
| `POST /api/uploads` | multipart image upload, sanitised filename, size/type limits |
| `GET /api/agent/schema` | full op schema for parity checks in the add-on |
| `POST /api/agent/plan`, `/recover` | prompt → validated plan; error → diagnosis |
| `GET /api/logs`, `GET/PATCH /api/config` | diagnostics and live settings |

Only `127.0.0.1` is bound. `security.py` enforces absolute paths, an image
suffix allow-list, a 32 MB size cap and `ensure_inside()` for file reads.

### Jobs (`jobs/`)

`JobManager` owns a `ThreadPoolExecutor` with **one worker**. On a 6 GB card two
concurrent model loads OOM both, so the queue is a hard rule, not a tuning knob.
States: `QUEUED → VALIDATING → LOADING_MODEL → GENERATING → PROCESSING →
IMPORTING → VALIDATING_OUTPUT → COMPLETED | FAILED | CANCELLED`.

`JobContext` gives handlers `progress()`, `stage()`, `log()` and
`check_cancelled()`; cancellation is checked between download chunks and between
inference stages, not mid-kernel. Jobs are persisted to SQLite as they change, so
`GET /api/jobs` is honest after a restart — unfinished rows are marked `FAILED`
with `backend restarted while job was running` rather than pretending to resume.

`image_to_3d` performs: input probe (open + verify + min 128 px) → adapter
selection → inference → `geometry.normalize_scale(target_max_dim)` → artifact
validation → result with timings. `text_to_3d` is the same code path with a
diffusion image generated first, and the result says so in a `chain` field.

### Inference runtime (`inference/runtime.py`)

One owner of the GPU. `prepare(adapter, required_mb, ctx)` picks the device,
unloads every other model, then compares free VRAM against 70% of the model's
requirement and raises `VramBudgetExceeded` with an actionable message instead of
letting CUDA OOM mid-run. `keep_models_loaded=1` by default; `cleanup()` calls
`gc.collect()`, `empty_cache()` and `ipc_collect()`.

Budgets are declared per model in `model_registry/registry.json`
(TripoSR: 3 800 MB VRAM, 6 GB RAM). `vram_budget_mb` in settings is the ceiling
the backend admits a job can use on this machine (4 600 MB by default, leaving
headroom for the Windows desktop).

### Models (`models/`)

`BaseAdapter` implements status detection (`NOT_INSTALLED / PARTIAL / INSTALLED /
INSTALLED_NOT_VERIFIED / DEPENDENCIES_MISSING / HARDWARE_INCOMPATIBLE`),
`install_verified()` (size checked download → rename), `missing_dependencies()`
and `describe()`.

A successful verify writes `<model_dir>\.verify.json` holding a
`{size, mtime_ns}` fingerprint per weight file; `status()` returns `INSTALLED`
only while that stamp matches the files on disk, so a re-download or a swapped
checkpoint silently returns to `INSTALLED_NOT_VERIFIED`. `describe()` exposes
`verified` and `verified_at` next to the status.

- **TripoSR** (`triposr.py`): vendored source, PyMCubes shim, `prepare_image`
  (alpha or rembg → square → 0.85 framing → grey composite, exactly what
  `tsr.system` expects), triplane forward, marching cubes at 128–320, GLB export,
  optional orbit preview.
- **U²-Net** (`u2net.py`): owns `u2net.onnx` and sets `U2NET_HOME` so rembg never
  silently downloads. Verify probes a synthetic disc and asserts centre alpha
  high / corners alpha low.
- **DreamShaper 8** (`textimage.py`): diffusers `StableDiffusionPipeline`, fp16,
  CPU offload, seed handling. Adapter complete; weights not installed.

Installers (`install.py`): `hf_snapshot` (explicit file list or allow-pattern
snapshot), `http_file`, and `fetch_git_zip` for source that has no wheel.
Downloads stream to `*.part`, resume with `Range`, detect short transfers and
retry, and compare the final byte count against the registry manifest.

### Agent (`agent/`)

`interpreter.py` is a deterministic regex/lexicon parser: it extracts the action,
entities (with counts and blueprint parameters), materials, proportions,
animation, lighting, style and — importantly — an `unsupported` list for words it
cannot honour ("facial rig", "retopologise", "multi-view"). `llm.py` optionally
calls a local OpenAI-compatible endpoint (`ASTRA3D_LLM_URL`), sanitises the JSON
back through the same lexicon and falls back to the parser on any failure.

`planner.py` turns an `Intent` plus a scene snapshot into steps. Rules:

- every step names an explicit target; nothing relies on "the active object"
  without the scene snapshot saying so,
- `resolve_target` reports `ambiguous` plus candidates instead of guessing,
- destructive ops (delete, boolean, decimate…) set `requires_confirmation`,
- steps are validated against `operations.OP_SCHEMA`; schema problems make the
  plan `executable: false`,
- unsupported requests become notes/questions, never silent no-ops.

`recovery.py` maps a failed step plus its error text to a bounded repair attempt
(attempt-scoped, so it cannot loop).

### Geometry and validation (`geometry/`, `validation/`)

Backend-side mesh work uses trimesh only: inspect (bounds, watertightness,
components, degenerate faces), repair (merge, fill, normals), normalise scale.
Validation produces named checks with severities and a summary, so the add-on can
show what actually failed.

## Add-on

Registered modules, dependencies first: `preferences → client → props → core.* →
ops.* → panels`. Registration is staged with an undo list, so a half-finished
register can be unwound exactly as far as it got (this matters on Blender version
quirks).

### Operation executor (`core/registry.py`)

The add-on's copy of the 35-operation contract. `execute_step()` routes an
`executor: blender` op to a handler, verifies postconditions (file exists; GLB
texture chunk parse for baked exports), pushes `bpy.ops.ed.undo_push` per step,
and stops on error. `schema_parity()` compares the add-on's schema with
`GET /api/agent/schema` at plan time; `agent_execute` refuses to run a plan when
the two disagree.

Assembly roots (an empty or an armature) stand in for their child meshes via
`_mesh_targets`/`_primary_mesh`, so material, repair, LOD, decimate, UV and bake
ops work on multi-part blueprints without special-casing every caller.

### Async work from Blender

Operators never block on inference. `astra3d.image_to_3d` submits a job and
stores its id on the scene props; a timer polls `GET /api/jobs/{id}`; when the
state is terminal the operator imports the artifact through
`exporters.import_mesh_file`, which measures the true world AABB from vertices
(glTF import also creates a helper icosphere bound as bone custom shape — it is
excluded from sizing and from validation).

### Bake path

`bake_vertex_colors` unwraps (Smart UV Project), creates an image, adds an
`EMIT` material that reads vertex colour, sets Cycles, bakes `EMIT`, retries on
CPU if the GPU pass fails, then saves the PNG. `export_asset` on a baked mesh
packs the image into the GLB.

## Data flow for one image-to-3D asset

1. User picks an image; add-on uploads or passes an absolute path.
2. Backend validates, selects TripoSR, removes the background (U²-Net), squares
   and frames the subject, runs the encoder, extracts a surface, exports GLB,
   normalises scale, validates, reports timings.
3. Add-on polls, imports the GLB at the requested size, then optionally unwraps,
   bakes, validates and exports.
4. Job history stays in SQLite; files stay under
   `%LOCALAPPDATA%\ASTRA3D\generated\<job_id>`.

Nothing leaves the machine at any point in that flow.

## Known structural limits

- Single GPU worker means a 20-minute download blocks inference. Intentional.
- The parser understands its documented vocabulary, not arbitrary prose; the LLM
  bridge is an opt-in escape hatch, not a bundled model.
- Add-on side geometry ops are built on bpy operators; extremely dense meshes
  (millions of faces) will be slow even though the backend is idle.
- GLB validation is existence + JSON-chunk texture inspection, not a full glTF
  schema validation.
