# Model compatibility and hardware

Everything here targets **local inference on 6 GB of VRAM**. Models that need
more memory are listed in the "not supported on this class of GPU" table rather
than quietly half-working.

## Tested hardware

| Component | Value |
|---|---|
| CPU | Intel Core i5-13500H (12 cores / 16 threads) |
| RAM | 16 GB (15.7 GB usable) |
| GPU | NVIDIA GeForce RTX 3050 Laptop 6 GB |
| Driver | 621.14 |
| Free VRAM at idle | ~4.7–5.1 GB (Windows desktop keeps the rest) |
| Disk | 111 GB free on `C:` at audit time |
| Blender | 5.2.0 LTS (bundled Python 3.13) |
| Backend Python | 3.11.17 |
| PyTorch | 2.14.1+cu126 (CUDA wheel, no toolkit install) |

The same code runs on any CUDA GPU with ≥4 GB free VRAM; a stronger card simply
allows higher marching-cubes resolution and a bigger `keep_models_loaded`.

## Models

### TripoSR — image to 3D

| Field | Value |
|---|---|
| Weights | `model.ckpt`, 1 677 246 742 B |
| Source | `stabilityai/TripoSR` on Hugging Face |
| Declared VRAM | ~3 800 MB at 256³ with chunk 8192 |
| Declared RAM | 6 GB |
| Input | one PNG/JPG/WEBP/TIFF/BMP, ≥ 128 px short side |
| Background | input alpha if present, else U²-Net via rembg |
| Output | GLB (vertex colours), OBJ/PLY available through trimesh |
| Resolution range | 128–320 marching-cubes grid (256 default) |
| Runtime state | verified — 9 892 verts / 19 780 faces from the bundled sphere probe; real photo: 77 716 verts / 155 428 faces at 256³ in 17.11 s |

Memory knobs, in the order you should touch them:

1. `triposr_marching_resolution` (256 → 192 → 128). Surface extraction is the
   spike; the encoder is comparatively cheap.
2. `triposr_chunk_size` (8192 → 4096 → 2048). Smaller chunks trade speed for a
   lower peak VRAM during query evaluation.
3. Unload other models (`POST /api/runtime/unload`) or close GPU-hungry apps
   before the job.

If `prepare()` sees less than 70% of the declared requirement free, it fails
before loading with a message telling you which knob to turn. It does not try to
"just run" and OOM halfway through.

### U²-Net (rembg) — background matting

| Field | Value |
|---|---|
| Weights | `u2net.onnx`, 175 997 641 B |
| Device | CPU (onnxruntime), no VRAM |
| Verified | yes — synthetic disc: centre alpha 255, corners 0/0/0/0, 0.61 s through the job queue |
| Licence | Apache-2.0 (weights), MIT (rembg code) |

Used as a preprocessing stage inside `image_to_3D`; it is not a job kind. Hair and
fur edges are imperfect, which is a property of U²-Net, not a bug.

### DreamShaper 8 (SD 1.5) — text to image

| Field | Value |
|---|---|
| Pipeline | diffusers `StableDiffusionPipeline`, fp16 |
| Declared VRAM | ~2 900 MB at 512×512 |
| Runtime state | installed and verified; real job generated a 512×512 image in 11.26 s at 30 steps |
| Role | first half of the text-to-3D chain only |

Text-to-3D is prompt → image → mesh. The UI labels it that way because it is not
a native text-to-3D model: mesh quality is bounded by the intermediate image.

## Where the VRAM goes (why 6 GB is enough)

- TripoSR encoder weights (~1.7 GB fp32 checkpoint) plus activations at 256³
  triplane queries are the peak; chunking bounds the query batch.
- UNet diffusion is never resident at the same time as TripoSR: the runtime
  unloads before loading, and the job queue serialises work.
- `keep_models_loaded = 1` means one resident model. Raise it only if your GPU
  has room for both.

## Not supported on this GPU class

| Model family | Why not |
|---|---|
| SDXL / FLUX / SD3 text-to-image | 8–16 GB class; fp8/quantised variants exist but are unverified here |
| Multi-view reconstruction (Zero123, InstantMesh, SV3D) | additional 6–10 GB and multi-image input; not implemented |
| Native text-to-3D (Shap-E style quality) | possible but produces very coarse geometry; deliberately not shipped as "text to 3D" |
| Gaussian-splat / NeRF output | no exporter path in this project |
| Facial/expression models, hair groom models | not implemented; the agent says so explicitly |

## CPU-only mode

Set `gpu_device = "cpu"` (or run on a machine without CUDA). U²-Net is CPU-native
anyway. TripoSR runs, but expect **minutes per mesh** instead of seconds, and
lower the resolution to 128. The API reports `device: cpu` in
`/api/runtime`, and job logs say `running on CPU — expect minutes, not seconds`.

## Model files and disk layout

```
%LOCALAPPDATA%\ASTRA3D\
  weights\triposr\model.ckpt + config.yaml
  weights\u2net\u2net.onnx
  weights\sd15-dreamshaper\...            (if installed)
  vendor\TripoSR\tsr\...                  (source, MIT)
```

Installs are size-checked. A file present but with the wrong size shows as
`PARTIAL`, not `INSTALLED`, and the installer resumes it.
