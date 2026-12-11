# Model and dependency licences

ASTRA3D's own code is MIT. Everything it downloads keeps its upstream licence;
this page is the inventory you need if you redistribute the project or its
outputs. Licence texts are not copied here — follow the links and keep the
notices with any redistribution.

## Models

| Model | Role | Code licence | Weights licence | Commercial use |
|---|---|---|---|---|
| [TripoSR](https://github.com/VAST-AI-Research/TripoSR) | image → mesh | MIT | MIT (`stabilityai/TripoSR`) | Yes; keep the MIT notice |
| [U²-Net](https://github.com/xuebinqin/U-2-Net) via rembg | background matting | MIT (rembg) | Apache-2.0 | Yes |
| [DreamShaper 8](https://huggingface.co/Lykon/dreamshaper-8) (SD 1.5) | text → image | Apache-2.0 (diffusers) | CreativeML OpenRAIL++-M | Yes, subject to the OpenRAIL++-M use-based restrictions |

Notes that matter in practice:

- **TripoSR** is MIT for both code and weights, which is why it is the default
  image-to-3D model here. Redistributing a copy of the weights means shipping the
  MIT copyright and permission notice.
- **DreamShaper 8 / SD 1.5** is *not* a free-for-anything licence: OpenRAIL++-M
  forbids the listed misuses (illegal content, harm, disinformation, etc.) and
  requires passing the restrictions on to downstream users. Keep the licence
  file with any redistributed copy. Meshes derived from its images inherit your
  obligations, not a blanket waiver.
- Model outputs are yours to use within those licences; the models do not grant
  rights to third-party training data that may appear in outputs.
- No model here phones home at inference time. Downloads happen only during
  install, from the hosts listed in `model_registry/registry.json`.

## Vendored source

| Project | How it is used | Licence |
|---|---|---|
| TripoSR `tsr/` | vendored under `%LOCALAPPDATA%\ASTRA3D\vendor\TripoSR` | MIT |
| `torchmcubes` API | replaced by `models/_shims/torchmcubes.py` on PyMCubes | MIT (shim is ours) |

## Python dependencies (installed, actual versions in `requirements.lock.txt`)

| Package | Licence |
|---|---|
| torch, torchvision | BSD-3-Clause |
| transformers, diffusers, huggingface-hub, accelerate, safetensors, tokenizers | Apache-2.0 |
| numpy | BSD-3-Clause |
| scipy | BSD-3-Clause |
| pillow | MIT-CMU |
| trimesh | MIT |
| PyMCubes | MIT |
| xatlas (python bindings) | MIT |
| rembg | MIT |
| onnxruntime | MIT |
| opencv-python-headless | Apache-2.0 |
| imageio | BSD-2-Clause |
| einops | MIT |
| omegaconf | BSD-3-Clause |
| fastapi, pydantic, python-multipart | MIT |
| uvicorn | BSD-3-Clause |
| psutil | BSD-3-Clause |
| pytest | MIT |

If you are shipping a commercial build, generate the authoritative list from the
real environment:

```powershell
& "$env:LOCALAPPDATA\ASTRA3D\venv\Scripts\python.exe" -m pip install pip-licenses
& "$env:LOCALAPPDATA\ASTRA3D\venv\Scripts\python.exe" -m piplicenses --format=markdown
```

## Blender

The add-on is an ordinary Blender add-on (`SPDX:MIT` in
`blender_manifest.toml`). Blender itself is GPL-2.0-or-later; that applies to
Blender, not to add-ons that call its Python API.
