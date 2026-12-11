# Test report

Every result below was produced on the target machine. Raw harness output is
printed as `ASTRA_TEST {json}` / `ASTRA_VERIFY {json}` and the Blender harnesses
also write `tests/last_result.json`, `tests/last_deep_result.json` and
`tests/last_produced_result.json`.

## Environment

| Item | Value |
|---|---|
| Date | 10 December 2026 |
| OS | Windows 11 build 26300 |
| CPU / RAM | i5-13500H, 15.7 GB |
| GPU / driver | RTX 3050 Laptop 6 GB, 621.14, ~4.9 GB free |
| Blender | 5.2.0 LTS |
| Backend Python | 3.11.17 in `%LOCALAPPDATA%\ASTRA3D\venv` |
| torch | 2.14.1+cu126, `cuda.is_available() == True` |
| transformers / diffusers | 4.57.6 / 0.35.2 |

## 1. Backend unit tests — PASS (15/15)

```
PYTHONPATH=backend  python -m pytest tests -q
...............                                                          [100%]
15 passed in 2.04s
```

Twelve planner/registry/api tests: operation-schema completeness (every required
param has a type entry), planner-emitted ops all exist in the schema, registry
JSON shape and licence fields, temple prompt parsing (entities + style + fog),
executable temple plan, knight plan orders `rig_humanoid` before
`apply_animation`, destructive delete requires confirmation, ambiguous target
resolution with an active-object tie-break, "make it look nicer" producing zero
steps instead of a fake asset, the verify stamp (below) promoting
`INSTALLED_NOT_VERIFIED` to `INSTALLED`, then dying when the weights change, a
snapshot install that stays `PARTIAL` until its completion marker lands, and an
OpenAPI build that guards the config-patch model against forward-ref errors.

Three download tests against a local server that intentionally drops the first
response halfway: the resume completes and the file matches byte-for-byte, a
complete `.part` is reused without any request, and a size mismatch keeps the
`.part` and raises.

## 2. Blender smoke — PASS (27 checks, 0 failures)

```
blender --background --factory-startup --python tests/blender_smoke.py
```

| Check | Result |
|---|---|
| import / register / unregister | clean |
| 35 operators registered | `astra3d.agent_plan`, `agent_run`, `image_to_3d`, `export_selected`, `validate_scene` present |
| humanoid blueprint | 2 212 verts, 2 206 faces, 19 parts |
| steel PBR preset | `ASTRA3D_steel`, 8 nodes, Principled, Base Color/Roughness/Normal linked |
| rig | 20 bones, method `existing vertex groups` |
| idle clip | 48 frames, 10 bones keyed |
| object validation | 13 checks, 0 failures, score 96/100 (UV map is a WARN) |
| temple | 9 objects, repair 2 900 → 2 888 verts, LODs for 9 parts |
| lighting / camera / fog | neutral mood sun+fill, camera at (6, −8, 4), fog volume |
| render settings | EEVEE, 8 samples, 256×256 |
| exports | GLB 520 016 B, GLTF 528 638 B (2 files), OBJ 865 708 B + 242 B `.mtl`, FBX 456 652 B, STL 876 084 B, PLY 923 801 B, BLEND 308 591 B — each lists only its own files |
| scene validation | 28 objects, 21 meshes, 12 634 tris, **0 mesh failures**, score 20/100 |
| preview render | 85 647 B PNG, EEVEE 256×256 |
| GLB re-import | `target_max_dim=1.4` → measured 0.545 × 0.1965 × 1.4, helper icosphere excluded |

The scene score of 20/100 is real: the smoke scene deliberately contains LOD
duplicates, an armature with no bound mesh, and objects without UVs, so
scene-wide checks warn. Mesh-level failures are zero. The score is a warning
aggregate, not an error count.

## 3. Blender deep operations — PASS (13 checks, 0 failures)

```
blender --background --factory-startup --python tests/blender_ops_deep.py
```

| Check | Result |
|---|---|
| register | clean |
| Cycles bake | 512×512, **2.44 s**, pixel spread 0.9804, PNG 75 383 B |
| baked PNG on disk | exists, 75 383 B |
| baked GLB | 170 176 B, glTF v2, **1 embedded image**, material `ASTRA3D_VertexColor_BakeBall` |
| build hero | 19 parts |
| IK rig | 22 bones, **2 IK constraints**, `existing vertex groups` |
| walk clip | 32 frames, 14 bones keyed, 45 F-curves |
| validate IK hero | 13 checks, 0 failures, 96/100 |
| boolean | cube 6 → 233 faces, applied, validation 100/100 |
| live agent | plan → execute, 5 steps |
| schema parity | `missing_in_addon: []`, `missing_in_backend: []`, `in_sync: true` |

The live agent run created a temple + stairs + material from a prompt, and the
executor applied each step with undo pushes. One honest warning appeared:
`builder ignored unsupported param 'ruined' for stairs` — the plan carried a
temple-wide parameter to a builder that does not use it. It was surfaced, not
silently dropped.

## 4. Model installation — PASS

| Model | Weight file | Bytes | Status |
|---|---|---|---|
| TripoSR | `model.ckpt` (HF `stabilityai/TripoSR`) | 1 677 246 742 | `INSTALLED` (verified) |
| U²-Net | `u2net.onnx` (rembg release) | 175 997 641 | `INSTALLED` (verified) |
| DreamShaper 8 | — | — | `NOT_INSTALLED` (optional) |
| TripoSR source | vendored zip from codeload | — | present in `vendor\TripoSR` |

Both downloads needed one resume: the first attempts were cut off mid-transfer
and the transfer loop picked up from the existing `.part`. The u2net attempt
also proved the size check works — the registry expected 176 144 017 B, the host
served 175 997 641 B, and the job failed instead of claiming success. After the
registry was corrected the complete `.part` was renamed without a second
download (job duration 0.07 s).

## 5. Model verification — PASS via the HTTP API

```
POST /api/models/triposr/verify {}
POST /api/models/u2net/verify   {}
```

| Model | Job | Result |
|---|---|---|
| TripoSR | `job_1a260541b6c_6f60`, 12.91 s | 9 892 verts / 19 780 faces, 128³ marching cubes, inference 1.98 s, watertight, `status: INSTALLED` |
| U²-Net | `job_1a260548853_6f60`, 0.73 s | centre alpha 255, corners `[0,0,0,0]`, 74.89 % transparent, `status: INSTALLED` |

Both use a synthetic input; they confirm the weights load, the CUDA/ONNX
kernels run and the exporters write real files. They are not quality
benchmarks, and the job result says so in its `note` field.

A successful verify writes `<model_dir>\.verify.json` with a
`{size, mtime_ns}` fingerprint of every weight file. `GET /api/models` then
reports `INSTALLED` plus `verified: true` / `verified_at`, and any weight file
that changes drops the model back to `INSTALLED_NOT_VERIFIED`. Stamps are
ignored while the manifest size check fails (`PARTIAL`).

## 6. Real image-to-3D job — PASS

`POST /api/jobs` with `TripoSR\examples\robot.png`, 256³ marching cubes, chunk
8192, offline mode:

| Metric | Value |
|---|---|
| Job | `job_1a2604ef1b7_3b14`, `COMPLETED`, 17.11 s |
| Mesh | 77 716 verts / 155 428 faces, `mesh_normalized.glb`, 3 036.8 kB |
| Bounding box | extents `[1.6, 1.5797, 1.1272]`, normalised to 1.6 max dim |
| Inference | 16.37 s on the RTX 3050 (256³) |
| Validation | 0 errors, 2 warnings (1 degenerate face, 2 disconnected pieces) |
| Colour | vertex colours from the NeRF colour field |
| Segmentation | input alpha channel (the example PNG already had one) |
| Preview | `preview.png` written next to the mesh |

Real background removal ran in the earlier probe: the same pipeline with an RGB
input used `u2net (rembg)` and reported `foreground_px [310, 311]`.

Peak VRAM stayed inside the 4 600 MB budget; the job queue reports free VRAM
before every start and runs one heavy job at a time.

## 7. Real artifact finishing in Blender — PASS (9/9 checks)

```
blender --background --factory-startup --python tests/blender_produced.py
```

Input: the `mesh_normalized.glb` from job `job_1a2604ef1b7_3b14`.

| Check | Result |
|---|---|
| import add-on / register | clean |
| import backend artifact | 1 object `geometry_0`, source span 1.6 → scale 0.875, dimensions 1.4 × 0.9863 × 1.3822 |
| validate imported mesh | 10 checks, 0 failures, score 88/100 |
| vertex colours survived | attribute `Color`, 77 716 verts / 155 428 faces |
| Smart UV Project | 1 UV layer `UVMap`, **coverage 0.9563** |
| Cycles bake | 512×512, **0.24 s**, PNG 98 038 B |
| export baked GLB | 22 469 476 B, glTF v2, **1 embedded image**, material `ASTRA3D_VertexColor_geometry_0` |
| validate after bake | 10 checks, 0 failures, score 92/100 |
| unregister | clean |

This is the full AI → Blender path: GPU inference, GLB import with vertex
colours, UV unwrap, texture bake, baked export. Bake time is for a 512² map; the
default 2048² costs more.

## 8. Geometry repair on real output — PASS

`POST /api/jobs` `mesh_repair` (`job_1a26058b712_3098`, 2.43 s) on the same
155 428-face mesh, trimesh 5.2.4 in the backend venv:

| Metric | Before | After |
|---|---|---|
| Vertices / faces | 77 716 / 155 428 | 77 698 / 155 392 |
| Degenerate faces | 1 | 0 |
| Non-manifold edges | 0 | 0 |
| Watertight | — | `true` (`closed surface`) |
| Validation | — | 0 errors, 1 warning (2 disconnected pieces) |

The repaired GLB was written to `generated\repair_check\mesh_repaired.glb` and
re-validated from disk, not from the in-memory mesh.

## 9. API and job queue — PASS

- `/health` returned live hardware: 5 009/6 144 MB VRAM free, driver `621.14`,
  101.2 GB disk, seven job kinds, `offline: true` after restart.
- Install, verify and inference jobs were submitted, polled and completed over
  HTTP; terminal states are `COMPLETED` / `FAILED` / `CANCELLED`.
- Single-worker ordering observed: a queued u2net job waited for the running
  TripoSR job, then finished immediately.
- A job interrupted by a backend restart was marked
  `FAILED: backend restarted while job was running`.

## 10. Blender add-on connection — PASS

```
blender --background --factory-startup --python tests/blender_connect.py
```

| Step | Result |
|---|---|
| install legacy add-on | copied to `%APPDATA%\Blender Foundation\Blender\5.2\scripts\addons\astra3d` |
| enable module | `astra3d` registered |
| preferences | `backend_url=http://127.0.0.1:8765`, `project_dir=<repo>`, `python_exe=<venv>`, `offline=true`, `auto_start_backend=false` |
| save user preferences | written to `%APPDATA%\Blender Foundation\Blender\5.2\config\userpref.blend` |
| ping `/health` | `status=ok`, GPU `NVIDIA GeForce RTX 3050 6GB Laptop GPU`, 5 009 MB VRAM free |
| list models | triposr `INSTALLED` (verified), u2net `INSTALLED` (verified), sd15 `NOT_INSTALLED` at the time |

A second check launched Blender **without** `--factory-startup` to prove
persistence: the add-on auto-loaded from user preferences, the stored
`backend_url` answered `/health` and the model list came back over HTTP.

## 11. Desktop deliverables — PASS (8/8 checks)

```
blender --background --factory-startup --python tests/blender_deliver.py -- \
    "<mesh>.glb" "C:\Users\ARYAN PANDEY\OneDrive\Desktop\ASTRA3D-Output\image-to-3d" astronaut
```

Input: `mesh_normalized.glb` from job `job_1a2604ef1b7_3b14`.

| Check | Result |
|---|---|
| import artifact | 1 object, scale 0.875, dimensions 1.4 × 0.9863 × 1.3822 |
| validate before bake | 0 failures, 88/100 |
| Smart UV Project | coverage 0.9563 |
| Cycles bake | **1024×1024, 0.64 s**, PNG 381 553 B |
| export baked GLB | 22 752 992 B, 1 embedded image |
| validate after bake | 0 failures, 92/100 |
| save `.blend` | 5 706 486 B |
| unregister | clean |

Folder `Desktop\ASTRA3D-Output\image-to-3d`: `mesh.glb`, `mesh_normalized.glb`,
`source_image.png`, `preview.png`, `astronaut_baked.glb`, `astronaut.blend`.

## 12. DreamShaper 8 install + real text-to-3D — PASS

Install job `job_1a2606fc7c8_3310`: the registry pins **13 fp16 files** with byte
sizes for the three big shards (unet 1 719 125 304 B, text_encoder 246 144 152 B,
vae 167 335 342 B). The project's resumable downloader fetched 2 034 MB in
**1 275.8 s (~1.6 MB/s)**; the earlier `snapshot_download` attempt stalled at
1.5 MB on the same network and was cancelled.

Verify job `job_1a26083a55b_3310`: `COMPLETED` in 24.77 s — pipeline load plus an
8-step 512×512 probe image in **4.34 s**. Result `status: INSTALLED`, and
`GET /api/models/sd15-dreamshaper` reports `verified: true`.

Real text-to-3D job `job_1a2608416dc_3310` (`COMPLETED`, **33.15 s**):

| Stage | Result |
|---|---|
| DreamShaper 8, 30 steps, seed 7 | 512×512 image in **11.26 s** |
| U²-Net matte | 185 × 436 px foreground kept |
| TripoSR at 256³ | **6.98 s** forward pass, 21.01 s for the whole adapter stage incl. extraction + GLB write |
| Mesh | 45 414 verts / 90 828 faces, watertight, 1 component |
| Validation | 0 errors, 1 warning (3 zero-area faces) |

Prompt: *"a small ceramic astronaut figurine standing, full body, centered,
plain light grey background, product photo, soft studio light"*.

Same mesh finished in Blender (`tests/blender_deliver.py`, 8/8 checks): import
88/100 → UV coverage 0.963 → 1024² bake 0.73 s → export 13 520 928 B → 92/100 →
`.blend` 3 699 748 B.

The API result carries the honest chain note: prompt → local diffusion image →
image-to-3D, not a native text-to-3D model.

## 13. Not yet tested (do not assume)

| Feature | Why |
|---|---|
| Local LLM interpreter | no local OpenAI-compatible server was configured; only the regex parser was used |
| Blender UI interaction (mouse clicking panels) | all Blender tests are headless scripts; operators were called directly |
| 2048² bake timings | only 512² was measured |
| Multi-image / multi-view reconstruction | not implemented in TripoSR |

Anything not in sections 1–12 is unproven regardless of how complete the code
looks.

## How to reproduce

```powershell
# backend tests
$env:PYTHONPATH = ".\backend"
& "$env:LOCALAPPDATA\ASTRA3D\venv\Scripts\python.exe" -m pytest tests -q

# Blender harnesses
& "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe" --background --factory-startup --python tests\blender_smoke.py
& "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe" --background --factory-startup --python tests\blender_ops_deep.py
& "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe" --background --factory-startup --python tests\blender_produced.py
& "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe" --background --factory-startup --python tests\blender_connect.py
& "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe" --background --factory-startup --python tests\blender_deliver.py -- `
    "$env:LOCALAPPDATA\ASTRA3D\generated\<job>\mesh_normalized.glb" ".\out" label

# model probes (no job queue involvement)
& "$env:LOCALAPPDATA\ASTRA3D\venv\Scripts\python.exe" tests\manual_verify.py u2net
& "$env:LOCALAPPDATA\ASTRA3D\venv\Scripts\python.exe" tests\manual_verify.py triposr
```
