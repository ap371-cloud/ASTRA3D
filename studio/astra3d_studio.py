"""ASTRA3D Studio - a small desktop front end for the local backend.

Pick an image (or type a prompt), press one button, and the backend job either
imports into a running Blender window or launches Blender with the result.

Everything local: the app talks to 127.0.0.1 only, starts the backend it finds in
the ASTRA3D data folder, and never uploads a file anywhere.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

TRUTHY = {"1", "true", "yes", "on"}
HOME = Path(os.environ.get("ASTRA3D_HOME") or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ASTRA3D")
REPO = Path(__file__).resolve().parents[1]
BLENDER_SCRIPT = Path(__file__).with_name("open_in_blender.py")
SETTINGS_PATH = HOME / "studio.json"
LOG_PATH = HOME / "logs" / "studio.log"
BACKEND_LOG = HOME / "logs" / "studio_backend.log"

BG = "#1b1b1f"
CARD = "#26262c"
CARD_HI = "#2f2f37"
TEXT = "#e8e8ec"
MUTED = "#9a9aa6"
ACCENT = "#f0a04b"
OK = "#5cc98a"
BAD = "#e46a6a"

DEFAULTS = {
    "backend_url": "http://127.0.0.1:8765",
    "blender_exe": r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe",
    "auto_backend": True,
    "auto_blender": True,
    "steps": 30,
    "seed": 7,
    "resolution": 256,
    "image_size": 512,
    "last_dir": str(Path.home() / "Pictures"),
}


def read_settings() -> dict:
    values = dict(DEFAULTS)
    if SETTINGS_PATH.is_file():
        try:
            values.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    return values


def write_settings(values: dict) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(values, indent=1), encoding="utf-8")


def venv_python() -> Path:
    return HOME / "venv" / "Scripts" / "python.exe"


def api(url: str, path: str, payload: dict | None = None, timeout: float = 15.0) -> dict:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url.rstrip("/") + path,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8") or "{}")


def log_line(text: str) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(f"{time.strftime('%H:%M:%S')} {text}\n")


class Studio(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("ASTRA3D Studio")
        self.geometry("1180x760")
        self.minsize(1000, 680)
        self.configure(bg=BG)

        self.settings = read_settings()
        self.events: queue.Queue = queue.Queue()
        self.image_path: str = ""
        self.thumb: tk.PhotoImage | None = None
        self.preview_photo: tk.PhotoImage | None = None
        self.active_job: str = ""
        self.last_result: dict | None = None
        self._cancel = threading.Event()
        self._backend_started_at = 0.0

        self._style()
        self._build()
        self._load_defaults()
        self.after(150, self._drain)
        self.after(200, self._health_tick)
        if self.settings.get("auto_backend"):
            self.after(400, self._ensure_backend)

    # ---------- layout ----------

    def _style(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT, fieldbackground=CARD_HI,
                        bordercolor="#3a3a44", lightcolor=CARD, darkcolor=BG)
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD)
        style.configure("TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("Card.TLabel", background=CARD, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("H1.TLabel", background=BG, foreground=TEXT, font=("Segoe UI Semibold", 16))
        style.configure("H2.TLabel", background=CARD, foreground=TEXT, font=("Segoe UI Semibold", 11))
        style.configure("Big.TButton", font=("Segoe UI Semibold", 11), padding=(14, 9))
        style.configure("Go.TButton", font=("Segoe UI Semibold", 11), padding=(14, 9),
                        background=ACCENT, foreground="#1b1b1f")
        style.map("Go.TButton", background=[("active", "#ffb765"), ("disabled", "#4a4a52")])
        style.configure("TButton", padding=(10, 6))
        style.configure("Progress.Horizontal.TProgressbar", background=ACCENT,
                        troughcolor=CARD_HI, borderwidth=0)
        style.configure("TSpinbox", arrowsize=11)
        self.option_add("*TCombobox*Listbox.background", CARD)
        self.option_add("*TCombobox*Listbox.foreground", TEXT)

    def _card(self, parent, **grid) -> ttk.Frame:
        frame = ttk.Frame(parent, style="Card.TFrame", padding=14)
        frame.grid(**grid)
        return frame

    def _build(self) -> None:
        root = ttk.Frame(self, padding=16)
        root.pack(fill="both", expand=True)
        root.columnconfigure(0, weight=0, minsize=300)
        root.columnconfigure(1, weight=1)
        root.columnconfigure(2, weight=1)
        root.rowconfigure(1, weight=1)

        header = ttk.Frame(root)
        header.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 14))
        ttk.Label(header, text="ASTRA3D Studio", style="H1.TLabel").pack(side="left")
        ttk.Label(header, text="  local AI 3D · nothing leaves this machine",
                  style="TLabel", foreground=MUTED).pack(side="left", padx=(6, 0))

        self.dot = tk.Canvas(header, width=10, height=10, bg=BG, highlightthickness=0)
        self.dot.pack(side="right", padx=(8, 4))
        self.dot_id = self.dot.create_oval(1, 1, 9, 9, fill=MUTED, outline="")
        self.backend_label = ttk.Label(header, text="backend: checking", style="TLabel")
        self.backend_label.pack(side="right", padx=(0, 6))
        ttk.Button(header, text="Settings", command=self._open_settings).pack(side="right", padx=6)
        self.start_button = ttk.Button(header, text="Start backend", command=self._ensure_backend)
        self.start_button.pack(side="right")

        self._build_image_card(root)
        self._build_prompt_card(root)
        self._build_job_card(root)

    def _build_image_card(self, root) -> None:
        card = self._card(root, row=1, column=0, sticky="nsew", padx=(0, 10))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text="Reference image", style="H2.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(card, text="PNG / JPG, object centered works best",
                  style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(2, 10))

        self.canvas = tk.Canvas(card, width=262, height=262, bg=CARD_HI,
                                highlightthickness=1, highlightbackground="#3a3a44")
        self.canvas.grid(row=2, column=0, pady=(0, 10))
        self.canvas.bind("<Button-1>", lambda _event: self._choose_image())
        self.canvas_hint = self.canvas.create_text(
            131, 131, text="click to choose\na picture", fill=MUTED,
            font=("Segoe UI", 11), justify="center",
        )

        row = ttk.Frame(card, style="Card.TFrame")
        row.grid(row=3, column=0, sticky="ew")
        ttk.Button(row, text="Choose image", command=self._choose_image).pack(side="left")
        ttk.Button(row, text="Clear", command=self._clear_image).pack(side="left", padx=6)

        self.image_name = ttk.Label(card, text="no image selected", style="Muted.TLabel", wraplength=260)
        self.image_name.grid(row=4, column=0, sticky="w", pady=(10, 0))

    def _build_prompt_card(self, root) -> None:
        card = self._card(root, row=1, column=1, sticky="nsew", padx=(0, 10))
        card.columnconfigure(0, weight=1)
        ttk.Label(card, text="Or describe it", style="H2.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(card, text="DreamShaper 8 draws it, TripoSR turns it into a mesh",
                  style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(2, 10))

        self.prompt = tk.Text(card, height=6, bg=CARD_HI, fg=TEXT, insertbackground=TEXT,
                              relief="flat", wrap="word", font=("Segoe UI", 10), padx=10, pady=8)
        self.prompt.grid(row=2, column=0, sticky="ew")
        self.prompt.insert("1.0", "a small ceramic astronaut figurine, full body, plain background")

        ttk.Label(card, text="Avoid", style="Muted.TLabel").grid(row=3, column=0, sticky="w", pady=(10, 2))
        self.negative = tk.Entry(card, bg=CARD_HI, fg=TEXT, insertbackground=TEXT,
                                 relief="flat", font=("Segoe UI", 9))
        self.negative.grid(row=4, column=0, sticky="ew", ipady=6)
        self.negative.insert(0, "blurry, low quality, multiple objects, text, cropped")

        grid = ttk.Frame(card, style="Card.TFrame")
        grid.grid(row=5, column=0, sticky="ew", pady=(12, 0))
        for column in range(3):
            grid.columnconfigure(column, weight=1)

        ttk.Label(grid, text="Steps", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        self.steps = ttk.Spinbox(grid, from_=8, to=60, width=6)
        self.steps.grid(row=1, column=0, sticky="w")

        ttk.Label(grid, text="Seed", style="Muted.TLabel").grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.seed = ttk.Spinbox(grid, from_=0, to=999999, width=8)
        self.seed.grid(row=1, column=1, sticky="w", padx=(10, 0))

        ttk.Label(grid, text="Mesh detail", style="Muted.TLabel").grid(row=0, column=2, sticky="w")
        self.resolution = ttk.Combobox(grid, values=["128", "256", "320"], width=6, state="readonly")
        self.resolution.grid(row=1, column=2, sticky="w")

        self.auto_blender = tk.BooleanVar(value=bool(self.settings.get("auto_blender")))
        tk.Checkbutton(card, text="Open the result in Blender when it finishes", variable=self.auto_blender,
                       bg=CARD, fg=TEXT, activebackground=CARD, activeforeground=TEXT,
                       selectcolor=CARD_HI, font=("Segoe UI", 9), anchor="w",
                       highlightthickness=0, bd=0).grid(row=6, column=0, sticky="w", pady=(12, 0))

    def _build_job_card(self, root) -> None:
        card = self._card(root, row=1, column=2, sticky="nsew")
        card.columnconfigure(0, weight=1)
        card.rowconfigure(4, weight=1)

        ttk.Label(card, text="Build", style="H2.TLabel").grid(row=0, column=0, sticky="w")
        buttons = ttk.Frame(card, style="Card.TFrame")
        buttons.grid(row=1, column=0, sticky="ew", pady=(8, 10))
        buttons.columnconfigure(0, weight=1)
        buttons.columnconfigure(1, weight=1)
        self.image_button = ttk.Button(buttons, text="Image → 3D", style="Go.TButton",
                                       command=self._run_image)
        self.image_button.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self.text_button = ttk.Button(buttons, text="Text → 3D", style="Big.TButton",
                                      command=self._run_text)
        self.text_button.grid(row=0, column=1, sticky="ew", padx=(5, 0))

        self.progress = ttk.Progressbar(card, style="Progress.Horizontal.TProgressbar", maximum=100)
        self.progress.grid(row=2, column=0, sticky="ew")
        self.stage = ttk.Label(card, text="idle", style="Muted.TLabel")
        self.stage.grid(row=3, column=0, sticky="w", pady=(4, 8))

        self.log_box = tk.Text(card, height=12, bg="#15151a", fg="#c9c9d4", relief="flat",
                               wrap="word", font=("Consolas", 9), padx=10, pady=8, state="disabled")
        self.log_box.grid(row=4, column=0, sticky="nsew")

        self.preview = tk.Label(card, bg=CARD, bd=0)
        self.preview.grid(row=5, column=0, pady=(10, 6))

        self.cancel_button = ttk.Button(card, text="Cancel job", command=self._cancel_job, state="disabled")
        self.cancel_button.grid(row=6, column=0, sticky="ew", pady=(4, 6))

        actions = ttk.Frame(card, style="Card.TFrame")
        actions.grid(row=7, column=0, sticky="ew")
        for column in range(3):
            actions.columnconfigure(column, weight=1)
        self.blender_button = ttk.Button(actions, text="Open in Blender", command=self._open_blender,
                                         state="disabled")
        self.blender_button.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.folder_button = ttk.Button(actions, text="Open folder", command=self._open_folder,
                                        state="disabled")
        self.folder_button.grid(row=0, column=1, sticky="ew", padx=4)
        self.save_button = ttk.Button(actions, text="Save GLB…", command=self._save_glb, state="disabled")
        self.save_button.grid(row=0, column=2, sticky="ew", padx=(4, 0))

    # ---------- state ----------

    def _load_defaults(self) -> None:
        self.steps.set(str(self.settings.get("steps", 30)))
        self.seed.set(str(self.settings.get("seed", 7)))
        self.resolution.set(str(self.settings.get("resolution", 256)))
        self._write_log(f"data folder: {HOME}")
        self._write_log(f"project: {REPO}")

    def _write_log(self, text: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"{time.strftime('%H:%M:%S')}  {text}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        log_line(text)

    def _health_tick(self) -> None:
        def probe() -> None:
            try:
                health = api(self.settings["backend_url"], "/health", timeout=3)
                self.events.put(("health", health))
            except Exception as exc:
                self.events.put(("health_down", str(exc)))

        threading.Thread(target=probe, daemon=True).start()
        self.after(2500, self._health_tick)

    def _drain(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "health":
                    gpu = (payload.get("gpu") or {})
                    self._set_backend(True, f"backend ready · {(gpu.get('name') or 'GPU').replace('NVIDIA ', '')}")
                elif kind == "health_down":
                    self._set_backend(False, "backend offline")
                elif kind == "log":
                    self._write_log(payload)
                elif kind == "progress":
                    state, progress, message = payload
                    self.progress["value"] = progress
                    self.stage.configure(text=f"{state.lower()} · {message}"[:120])
                elif kind == "done":
                    self._finish(payload)
                elif kind == "failed":
                    self._fail(payload)
        except queue.Empty:
            pass
        self.after(120, self._drain)

    def _set_backend(self, up: bool, text: str) -> None:
        self.dot.itemconfigure(self.dot_id, fill=OK if up else BAD)
        self.backend_label.configure(text=text)
        self.start_button.configure(state="disabled" if up else "normal")

    def _ensure_backend(self) -> None:
        try:
            api(self.settings["backend_url"], "/health", timeout=2)
            self._set_backend(True, "backend ready")
            return
        except Exception:
            pass
        python = venv_python()
        if not python.is_file():
            messagebox.showerror("ASTRA3D Studio", f"backend venv missing:\n{python}\n\nrun setup.ps1 first")
            return
        BACKEND_LOG.parent.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        env.update({
            "PYTHONPATH": str(REPO / "backend"),
            "ASTRA3D_HOME": str(HOME),
            "ASTRA3D_OFFLINE": "0" if os.environ.get("ASTRA3D_ONLINE") in TRUTHY else "1",
        })
        port = self.settings["backend_url"].rsplit(":", 1)[-1].strip("/")
        env["ASTRA3D_PORT"] = port
        log_file = BACKEND_LOG.open("a", encoding="utf-8")
        subprocess.Popen([str(python), "-m", "astra3d"], cwd=str(REPO), env=env,
                         stdout=log_file, stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._backend_started_at = time.time()
        self._write_log(f"started local backend on port {port}")
        self._set_backend(False, "backend starting…")

    # ---------- image ----------

    def _choose_image(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose a reference image",
            initialdir=self.settings.get("last_dir"),
            filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.bmp"), ("All files", "*.*")],
        )
        if path:
            self._set_image(path)

    def _set_image(self, path: str) -> None:
        self.image_path = path
        self.settings["last_dir"] = str(Path(path).parent)
        write_settings(self.settings)
        self.image_name.configure(text=Path(path).name)
        try:
            from PIL import Image, ImageTk

            with Image.open(path) as image:
                image = image.convert("RGB")
                image.thumbnail((256, 256))
                self.thumb = ImageTk.PhotoImage(image)
            self.canvas.delete("all")
            self.canvas.create_image(131, 131, image=self.thumb)
            self.canvas.create_rectangle(0, 0, 261, 261, outline="#3a3a44")
        except Exception as exc:
            self.canvas.delete("all")
            self.canvas.create_text(131, 131, text="preview failed\n(backend can still read it)",
                                    fill=MUTED, justify="center")
            self._write_log(f"thumbnail failed: {exc}")
        self._write_log(f"image: {path}")

    def _clear_image(self) -> None:
        self.image_path = ""
        self.image_name.configure(text="no image selected")
        self.canvas.delete("all")
        self.canvas.create_text(131, 131, text="click to choose\na picture", fill=MUTED,
                                justify="center", font=("Segoe UI", 11))

    # ---------- jobs ----------

    def _run_image(self) -> None:
        if not self.image_path:
            messagebox.showinfo("ASTRA3D Studio", "pehle koi image choose karo (left side).")
            return
        params = {"image_path": self.image_path, "resolution": int(self.resolution.get() or 256)}
        self._submit("image_to_3d", params, Path(self.image_path).stem or "model")

    def _run_text(self) -> None:
        prompt = self.prompt.get("1.0", "end").strip()
        if len(prompt) < 4:
            messagebox.showinfo("ASTRA3D Studio", "prompt thoda bada likho (4+ characters).")
            return
        params = {
            "prompt": prompt,
            "negative_prompt": self.negative.get().strip(),
            "steps": int(self.steps.get() or 30),
            "seed": int(self.seed.get() or 0),
            "size": int(self.settings.get("image_size", 512)),
            "resolution": int(self.resolution.get() or 256),
        }
        self._submit("text_to_3d", params, prompt[:40].replace(" ", "_").strip("_") or "prompt")

    def _submit(self, kind: str, params: dict, label: str) -> None:
        self._cancel.clear()
        self.active_job = ""
        self.set_busy(True)
        self.progress["value"] = 0
        self.stage.configure(text="submitting…")
        self.preview.configure(image="")
        self.blender_button.configure(state="disabled")
        self.folder_button.configure(state="disabled")
        self.save_button.configure(state="disabled")
        self._write_log(f"submitting {kind}")

        def work() -> None:
            try:
                job = api(self.settings["backend_url"], "/api/jobs", {"kind": kind, "params": params}, timeout=30)
            except Exception as exc:
                self.events.put(("failed", f"submit failed: {exc}"))
                return
            self.active_job = job["id"]
            self.events.put(("log", f"job {job['id']} queued"))
            while not self._cancel.is_set():
                try:
                    job = api(self.settings["backend_url"], f"/api/jobs/{job['id']}", timeout=15)
                except Exception as exc:
                    self.events.put(("log", f"poll error: {exc}"))
                    time.sleep(2)
                    continue
                self.events.put(("progress", (job["state"], int(job.get("progress") or 0),
                                             job.get("message") or "")))
                if job["state"] in {"COMPLETED", "FAILED", "CANCELLED"}:
                    if job["state"] == "COMPLETED":
                        self.events.put(("done", {"job": job, "label": label}))
                    else:
                        self.events.put(("failed", job.get("error") or job.get("message") or job["state"]))
                    return
                time.sleep(1.2)
            self.events.put(("failed", "cancelled"))

        threading.Thread(target=work, daemon=True).start()

    def _cancel_job(self) -> None:
        if not self.active_job:
            return
        self._cancel.set()
        try:
            api(self.settings["backend_url"], f"/api/jobs/{self.active_job}/cancel", {})
            self._write_log("cancel requested")
        except Exception as exc:
            self._write_log(f"cancel failed: {exc}")

    def set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        for widget in (self.image_button, self.text_button):
            widget.configure(state=state)
        self.cancel_button.configure(state="normal" if busy else "disabled")

    def _finish(self, payload: dict) -> None:
        job = payload["job"]
        result = job.get("result") or {}
        files = result.get("files") or {}
        mesh = files.get("mesh") or ""
        preview = files.get("preview") or ""
        self.last_result = {"mesh": mesh, "preview": preview, "job": job.get("id"),
                            "folder": str(Path(mesh).parent) if mesh else "", "label": payload["label"]}
        self.set_busy(False)
        self.progress["value"] = 100
        artifact = result.get("artifact") or {}
        timing = result.get("timings") or {}
        self.stage.configure(
            text=f"done in {job.get('duration_s', 0):.1f} s · "
                 f"{artifact.get('vertex_count', 0):,} verts / {artifact.get('face_count', 0):,} faces"
        )
        self._write_log(f"completed: {mesh}")
        if timing:
            self._write_log(f"  inference {timing.get('inference_s')} s, total {timing.get('total_s')} s")
        validation = result.get("validation") or {}
        self._write_log(f"  validation: {validation.get('error_count', 0)} errors, "
                        f"{validation.get('warning_count', 0)} warnings")
        if preview and Path(preview).is_file():
            self._show_preview(Path(preview))
        if mesh:
            self.blender_button.configure(state="normal")
            self.save_button.configure(state="normal")
        self.folder_button.configure(state="normal")
        if mesh and self.auto_blender.get():
            self.after(300, self._open_blender)

    def _fail(self, message: str) -> None:
        self.set_busy(False)
        self.progress["value"] = 0
        self.stage.configure(text="failed")
        self._write_log(f"FAILED: {message}")

    def _show_preview(self, path: Path) -> None:
        try:
            from PIL import Image, ImageTk

            with Image.open(path) as image:
                image = image.convert("RGB")
                image.thumbnail((300, 190))
                self.preview_photo = ImageTk.PhotoImage(image)
            self.preview.configure(image=self.preview_photo)
        except Exception as exc:
            self._write_log(f"preview failed: {exc}")

    # ---------- results ----------

    def _open_blender(self) -> None:
        if not self.last_result or not self.last_result.get("mesh"):
            return
        blender = Path(self.settings.get("blender_exe", ""))
        if not blender.is_file():
            messagebox.showerror("ASTRA3D Studio", "Blender exe nahi mila. Settings me path set karo.")
            return
        mesh = self.last_result["mesh"]
        self._write_log(f"opening Blender with {Path(mesh).name}")
        subprocess.Popen([str(blender), "--python", str(BLENDER_SCRIPT), "--", mesh],
                         cwd=str(REPO))

    def _open_folder(self) -> None:
        folder = (self.last_result or {}).get("folder")
        if folder and Path(folder).is_dir():
            os.startfile(folder)

    def _save_glb(self) -> None:
        if not self.last_result or not self.last_result.get("mesh"):
            return
        source = Path(self.last_result["mesh"])
        target = filedialog.asksaveasfilename(
            title="Save mesh", defaultextension=".glb", initialfile=source.name,
            filetypes=[("glTF binary", "*.glb"), ("All files", "*.*")],
        )
        if not target:
            return
        shutil.copyfile(source, target)
        self._write_log(f"saved {target}")

    # ---------- settings ----------

    def _open_settings(self) -> None:
        window = tk.Toplevel(self)
        window.title("Settings")
        window.configure(bg=BG)
        window.geometry("620x300")
        window.transient(self)

        fields = [
            ("Backend URL", "backend_url"),
            ("Blender executable", "blender_exe"),
        ]
        entries = {}
        for row, (label, key) in enumerate(fields):
            ttk.Label(window, text=label).grid(row=row, column=0, sticky="w", padx=14, pady=(14 if row == 0 else 6, 0))
            entry = tk.Entry(window, bg=CARD_HI, fg=TEXT, insertbackground=TEXT, relief="flat", width=56)
            entry.insert(0, str(self.settings.get(key, "")))
            entry.grid(row=row, column=1, sticky="ew", padx=(10, 8), pady=(14 if row == 0 else 6, 0), ipady=5)
            entries[key] = entry
        window.columnconfigure(1, weight=1)

        def browse() -> None:
            path = filedialog.askopenfilename(title="Blender executable",
                                              filetypes=[("Blender", "blender.exe"), ("All files", "*.*")])
            if path:
                entries["blender_exe"].delete(0, "end")
                entries["blender_exe"].insert(0, path)

        ttk.Button(window, text="Browse…", command=browse).grid(row=1, column=2, padx=(0, 14), pady=(6, 0))

        auto = tk.BooleanVar(value=bool(self.settings.get("auto_backend", True)))
        auto_blend = tk.BooleanVar(value=self.auto_blender.get())
        tk.Checkbutton(window, text="Start the backend automatically", variable=auto,
                       bg=BG, fg=TEXT, selectcolor=CARD_HI, activebackground=BG,
                       activeforeground=TEXT, anchor="w", highlightthickness=0).grid(
            row=2, column=0, columnspan=3, sticky="w", padx=14, pady=(16, 0))
        tk.Checkbutton(window, text="Open results in Blender automatically", variable=auto_blend,
                       bg=BG, fg=TEXT, selectcolor=CARD_HI, activebackground=BG,
                       activeforeground=TEXT, anchor="w", highlightthickness=0).grid(
            row=3, column=0, columnspan=3, sticky="w", padx=14, pady=(6, 0))

        def save() -> None:
            self.settings["backend_url"] = entries["backend_url"].get().strip() or DEFAULTS["backend_url"]
            self.settings["blender_exe"] = entries["blender_exe"].get().strip()
            self.settings["auto_backend"] = bool(auto.get())
            self.settings["auto_blender"] = bool(auto_blend.get())
            self.settings["steps"] = int(self.steps.get() or 30)
            self.settings["seed"] = int(self.seed.get() or 0)
            self.settings["resolution"] = int(self.resolution.get() or 256)
            self.auto_blender.set(bool(auto_blend.get()))
            write_settings(self.settings)
            self._write_log("settings saved")
            window.destroy()

        ttk.Button(window, text="Save", style="Go.TButton", command=save).grid(
            row=4, column=0, columnspan=3, sticky="e", padx=14, pady=18)

    # ---------- file drop (optional) ----------

    def enable_drop(self) -> None:
        try:
            from tkinterdnd2 import DND_FILES
        except ImportError:
            return

        def drop(event) -> None:
            path = event.data.strip("{}").split("} {")[0]
            if Path(path).is_file():
                self._set_image(path)

        try:
            self.canvas.drop_target_register(DND_FILES)
            self.canvas.dnd_bind("<<Drop>>", drop)
            self._write_log("drag and drop enabled")
        except Exception:
            pass


def main() -> int:
    app = Studio()
    app.enable_drop()
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
