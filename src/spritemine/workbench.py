"""SpriteMine native Explore, Create and Export workbench."""
from __future__ import annotations

import argparse
import copy
import json
import os
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from .workbench_model import (IMAGE_SUFFIXES, Cancelled, Library, Media, Scene, copy_file, export_scene,
                              new_scene, open_rom, write_json)

BG, PANEL, INK, MUTED, ACCENT = "#191a1e", "#24252b", "#f3efe8", "#b9b5af", "#e8b178"


def default_cache():
    for parent in Path(__file__).resolve().parents:
        if parent.name.upper() == "ROMMAGE":
            return parent / "OUTPUT" / "Workbench"
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SpriteMine"


class Workbench:
    def __init__(self, root, cache, library=None):
        self.root, self.cache = root, Path(cache)
        self.library = None
        self.media = self.scene = None
        self.recipe = new_scene()
        self.results = queue.Queue()
        self.log_lines = queue.Queue()
        self.cancel = threading.Event()
        self.log_window = self.log_text = None
        self.saved_recipe = new_scene()
        self.busy = False
        self.playing = False
        self.started = 0.0
        self.photo = None
        self.selected = None
        self.zoom = {"explore": "Fit", "create": "Fit"}
        self.pan = {"explore": [0, 0], "create": [0, 0]}
        self.drag_origin = None
        self.root.title("SpriteMine Workbench")
        self.root.geometry(f"{min(1350, root.winfo_screenwidth() - 40)}x{min(850, root.winfo_screenheight() - 100)}")
        self.root.minsize(940, 600)
        self.root.configure(bg=BG)
        self.root.option_add("*Font", "{Segoe UI} 10")
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=INK, fieldbackground=PANEL, bordercolor=PANEL)
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", padding=(24, 10), background=PANEL)
        style.map("TNotebook.Tab", background=[("selected", "#37383e")], foreground=[("selected", ACCENT)])
        style.configure("Treeview", background=PANEL, fieldbackground=PANEL, rowheight=26)
        style.map("Treeview", background=[("selected", "#544438")], foreground=[("selected", INK)])
        style.configure("TButton", padding=6)
        style.map("TButton", background=[("active", "#414249")])
        style.configure("TEntry", insertcolor=INK)
        style.configure("TCombobox", arrowsize=14)
        style.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", INK)])
        root.option_add("*TCombobox*Listbox.background", PANEL)
        root.option_add("*TCombobox*Listbox.foreground", INK)
        toolbar = ttk.Frame(root, padding=10)
        toolbar.pack(fill="x")
        ttk.Label(toolbar, text="SpriteMine", font=("Segoe UI", 19, "bold"), foreground=ACCENT).pack(side="left", padx=(0, 24))
        self.library_name = tk.StringVar(value="Open a ROM to build your library")
        ttk.Label(toolbar, textvariable=self.library_name).pack(side="left", fill="x", expand=True)
        ttk.Button(toolbar, text="Open ROM…", command=self.choose_rom).pack(side="right", padx=4)
        ttk.Button(toolbar, text="Open library…", command=self.choose_library).pack(side="right", padx=4)
        footer = ttk.Frame(root)
        footer.pack(side="bottom", fill="x")
        self.status = tk.StringVar(value="Ready")
        ttk.Label(footer, textvariable=self.status, padding=(12, 7), foreground=MUTED).pack(side="left", fill="x", expand=True)
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=140)
        self.log_button = ttk.Button(footer, text="Build log", command=self.show_log)
        self.cancel_button = ttk.Button(footer, text="Cancel", command=self.cancel_build)
        self.tabs = ttk.Notebook(root)
        self.tabs.pack(fill="both", expand=True, padx=10)
        self.explore, self.create, self.export = (ttk.Frame(self.tabs, padding=8) for _ in range(3))
        for frame, name in zip((self.explore, self.create, self.export), ("Explore", "Create", "Export")):
            self.tabs.add(frame, text=name)
        self.tabs.bind("<<NotebookTabChanged>>", self.change_tab)
        self.build_explore()
        self.build_create()
        self.build_export()
        root.after(50, self.poll)
        root.after(40, self.animate)
        root.protocol("WM_DELETE_WINDOW", self.close)
        if library:
            self.background(lambda: Library(library), self.set_library, "Verifying library…")

    def background(self, work, callback, status, cancellable=False):
        if self.busy:
            self.status.set("Another operation is running")
            return
        self.busy = True
        self.cancel.clear()
        self.status.set(status)
        self.progress.pack(side="right", padx=6)
        self.progress.start(15)
        if cancellable:
            self.cancel_button.pack(side="right", padx=4)
            self.log_button.pack(side="right", padx=4)
            self.log_lines.put(None)
        def run():
            try:
                self.results.put((callback, work(), None))
            except Cancelled:
                self.results.put((callback, None, Cancelled))
            except Exception as error:
                self.results.put((callback, None, str(error)))
        threading.Thread(target=run, daemon=True).start()

    def poll(self):
        while True:
            try:
                line = self.log_lines.get_nowait()
            except queue.Empty:
                break
            if line is None:
                if self.log_text:
                    self.log_text.delete("1.0", "end")
            else:
                if line.strip():
                    self.status.set(f"Building: {line.strip()[:160]}")
                if self.log_text:
                    self.log_text.insert("end", line + "\n")
                    self.log_text.see("end")
        try:
            callback, result, error = self.results.get_nowait()
            self.busy = False
            self.progress.stop()
            for widget in (self.progress, self.cancel_button):
                widget.pack_forget()
            if error is Cancelled:
                self.status.set("Cancelled. Nothing was published.")
            elif error:
                self.status.set(error)
                messagebox.showerror("SpriteMine", error)
            else:
                self.guard(lambda: callback(result))
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def cancel_build(self):
        self.cancel.set()
        self.status.set("Cancelling…")

    def show_log(self):
        if self.log_window and self.log_window.winfo_exists():
            self.log_window.lift()
            return
        self.log_window = tk.Toplevel(self.root)
        self.log_window.title("SpriteMine build log")
        self.log_window.geometry("800x400")
        self.log_text = tk.Text(self.log_window, bg=PANEL, fg=INK, wrap="none")
        self.log_text.pack(fill="both", expand=True)

    def dirty(self):
        return self.recipe != self.saved_recipe

    def confirm_discard(self):
        return not self.dirty() or messagebox.askyesno(
            "SpriteMine", "The current scene has unsaved changes. Discard them?")

    def close(self):
        if self.busy and not messagebox.askyesno("SpriteMine", "An operation is still running. Quit anyway?"):
            return
        if not self.confirm_discard():
            return
        self.cancel.set()
        self.root.destroy()

    def guard(self, action):
        try:
            return action()
        except Exception as error:
            self.status.set(str(error))
            messagebox.showerror("SpriteMine", str(error))

    def choose_rom(self):
        path = filedialog.askopenfilename(filetypes=[("NES ROM", "*.nes *.zip"), ("All files", "*.*")])
        if path and self.confirm_discard():
            existing, cancel = self.library, self.cancel
            self.background(lambda: open_rom(path, self.cache, existing, self.log_lines.put, cancel),
                            self.set_library,
                            "Preparing full ROM library. First import can take a long time…",
                            cancellable=True)

    def choose_library(self):
        path = filedialog.askdirectory()
        if path and self.confirm_discard():
            self.background(lambda: Library(path), self.set_library, "Verifying library…")

    def set_library(self, library):
        self.stop()
        if self.media:
            self.media.close()
            self.media = None
        self.selected = None
        self.library = library
        self.visual_player.pack_forget()
        if library.visual_archive:
            self.visual_player.pack(side="left", padx=4)
        self.audio_player.pack_forget()
        if library.sound_archive:
            self.audio_player.pack(side="left", padx=6)
        title = {"smb1": "Super Mario Bros.", "tengen": "Tetris (Tengen)"}.get(library.game, "Super Mario Bros. 3")
        self.library_name.set(f"{title}   ·   {len(library.entries):,} assets")
        self.recipe = new_scene()
        self.saved_recipe = new_scene()
        self.update_scene()
        self.refresh_tree()
        self.status.set(f"Verified {library.checked:,} files   ·   {library.directory}")

    def build_explore(self):
        left = ttk.Frame(self.explore, width=275)
        left.pack(side="left", fill="y", padx=(0, 8))
        self.query = tk.StringVar()
        ttk.Entry(left, textvariable=self.query, width=30).pack(fill="x", pady=(0, 6))
        self.query.trace_add("write", lambda *_: self.refresh_tree())
        self.category = tk.StringVar(value="All sections")
        category = ttk.Combobox(left, textvariable=self.category, state="readonly",
                                values=("All sections", "graphics", "sprites", "levels", "audio", "links"))
        category.pack(fill="x", pady=(0, 6))
        category.bind("<<ComboboxSelected>>", lambda _: self.refresh_tree())
        self.tree = ttk.Treeview(left, columns=("label",), show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="Asset")
        self.tree.heading("label", text="Origin")
        self.tree.column("#0", width=210)
        self.tree.column("label", width=75)
        scroll = ttk.Scrollbar(left, command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.guard(self.select_asset))
        right = ttk.Frame(self.explore, width=300)
        right.pack(side="right", fill="y", padx=(8, 0))
        ttk.Label(right, text="Inspector", font=("Segoe UI", 13, "bold")).pack(anchor="w", pady=5)
        self.inspector = tk.Text(right, width=34, bg=PANEL, fg=INK, relief="flat", wrap="word")
        self.inspector.pack(fill="both", expand=True)
        ttk.Button(right, text="Use as background", command=lambda: self.guard(lambda: self.use_asset(True))).pack(fill="x", pady=3)
        ttk.Button(right, text="Add actor / layer", command=lambda: self.guard(lambda: self.use_asset(False))).pack(fill="x", pady=3)
        ttk.Button(right, text="Export selected media…", command=lambda: self.guard(self.copy_media)).pack(fill="x", pady=3)
        center = ttk.Frame(self.explore)
        center.pack(fill="both", expand=True)
        self.role = tk.StringVar()
        self.roles = ttk.Combobox(center, textvariable=self.role, state="readonly")
        self.roles.pack(fill="x", pady=(0, 6))
        self.roles.bind("<<ComboboxSelected>>", lambda _: self.guard(self.load_media))
        self.preview = tk.Canvas(center, bg=PANEL, highlightthickness=0)
        self.preview.pack(fill="both", expand=True)
        controls = ttk.Frame(center)
        controls.pack(anchor="w")
        ttk.Button(controls, text="Play WAV", command=lambda: self.guard(self.play_audio)).pack(side="left")
        self.visual_player = ttk.Button(controls, text="Open visual gallery",
                                        command=lambda: self.guard(lambda: self.open_archive(self.library.visual_archive)))
        self.audio_player = ttk.Button(controls, text="Open sound archive",
                                       command=lambda: self.guard(lambda: self.open_archive(self.library.sound_archive)))
        self.preview.bind("<Configure>", lambda _: self.render_active())
        self.bind_pan(self.preview, "explore")
        self.controls(center, "explore")

    def controls(self, frame, which):
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=6)
        ttk.Button(bar, text="Play / pause", command=self.toggle).pack(side="left")
        ttk.Button(bar, text="Restart", command=lambda: self.seek(0)).pack(side="left", padx=3)
        value = tk.DoubleVar()
        scale = ttk.Scale(bar, from_=0, to=1000, variable=value,
                          command=lambda v: self.scrub(which, v))
        scale.pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(bar, text="Step", command=lambda: self.seek(self.current + 40)).pack(side="left")
        zoom = ttk.Combobox(bar, values=("Fit", "1×", "2×", "3×", "4×"), width=5, state="readonly")
        zoom.set("Fit")
        zoom.pack(side="left", padx=6)
        zoom.bind("<<ComboboxSelected>>", lambda _: self.set_zoom(which, zoom.get()))
        setattr(self, which + "_slider", value)
        self.current = 0

    def set_zoom(self, which, value):
        self.zoom[which] = value
        self.pan[which] = [0, 0]
        self.render_active()

    def bind_pan(self, canvas, which):
        def start(event):
            self.drag_origin = (event.x, event.y)
        def drag(event):
            if self.drag_origin is not None:
                x, y = self.drag_origin
                self.pan[which][0] += event.x - x
                self.pan[which][1] += event.y - y
                self.drag_origin = (event.x, event.y)
                self.render_active()
        canvas.bind("<ButtonPress-1>", start)
        canvas.bind("<B1-Motion>", drag)
        canvas.bind("<ButtonRelease-1>", lambda _: setattr(self, "drag_origin", None))

    def refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        if not self.library:
            return
        needle = self.query.get().casefold()
        section = self.category.get()
        for entry in sorted(self.library.entries.values(), key=lambda item: item["name"].casefold()):
            if section != "All sections" and entry["section"] != section:
                continue
            if needle not in (" ".join([entry["id"], entry["name"], entry["kind"], *entry["tags"]])).casefold():
                continue
            self.tree.insert("", "end", iid=entry["id"], text=entry["name"], values=(entry["label"],))

    def select_asset(self):
        selection = self.tree.selection()
        if not selection:
            return
        self.selected = self.library.entries[selection[0]]
        paths = [item["path"] for item in self.selected["files"]]
        paths.sort(key=lambda path: (Path(path).suffix.lower() not in (".gif", ".apng"), "/animations/" not in path, path))
        self.roles.configure(values=paths)
        self.role.set(paths[0] if paths else "")
        details = dict(self.selected)
        if self.selected.get("loop"):
            loops = json.loads((self.library.directory / "loops.json").read_text("utf-8"))
            group, key = self.selected["loop"].split(":", 1)
            details["loop_recipe"] = loops.get(group, {}).get(key)
        self.inspector.delete("1.0", "end")
        self.inspector.insert("1.0", json.dumps(details, indent=2))
        self.load_media()

    def load_media(self):
        self.stop()
        if self.media:
            self.media.close()
            self.media = None
        self.preview.delete("all")
        self.pan["explore"] = [0, 0]
        self.current = 0
        if self.role.get():
            path = self.library.path(self.role.get())
            if path.suffix.lower() in IMAGE_SUFFIXES:
                self.media = Media(path)
            else:
                self.preview.create_text(20, 20, anchor="nw", text=path.name, fill=INK)
        self.render_active()

    def open_archive(self, relative):
        import webbrowser
        self.stop()
        path = self.library.path(relative)
        if not path.is_file() or not webbrowser.open(path.as_uri()):
            raise ValueError(f"Could not open {path}")

    def play_audio(self):
        source = self.library.resolve(self.reference())
        if source.suffix.lower() != ".wav":
            raise ValueError("Select WAV audio first")
        import winsound
        winsound.PlaySound(str(source), winsound.SND_FILENAME | winsound.SND_ASYNC)

    def reference(self):
        if not self.selected or not self.role.get():
            raise ValueError("Select an asset and media first")
        return self.library.reference(self.selected["id"], self.role.get())

    def use_asset(self, background):
        ref = self.reference()
        if not self.media:
            raise ValueError("Choose image or animation media")
        recipe = copy.deepcopy(self.recipe)
        if background:
            recipe["background"] = ref
            recipe["size"] = list(self.media.image.size)
        else:
            recipe["layers"].append({"asset": ref, "x": 0, "y": 0, "to_x": 0, "to_y": 0,
                                           "period_ms": self.recipe["duration_ms"], "phase_ms": 0,
                                           "scale": 1, "visible": True})
        self.update_scene(recipe)
        if not background:
            self.layers.selection_set(len(recipe["layers"]) - 1)
            self.inspect_layer()
        self.tabs.select(self.create)

    def copy_media(self):
        ref = self.reference()
        source = self.library.resolve(ref)
        destination = filedialog.asksaveasfilename(initialfile=source.name, defaultextension=source.suffix,
                                                   filetypes=[(f"{source.suffix} media", f"*{source.suffix}")])
        if destination:
            target = Path(destination)
            if target.suffix.lower() != source.suffix.lower():
                raise ValueError("Keep the original extension")
            copy_file(source, target, overwrite=True)  # the save dialog already confirmed replacing
            self.status.set(f"Exported {target}")

    def build_create(self):
        bar = ttk.Frame(self.create)
        bar.pack(fill="x", pady=(0, 8))
        for name, cmd in (("New scene", self.reset_scene), ("Open project…", self.load_project),
                          ("Save project…", self.save_project)):
            ttk.Button(bar, text=name, command=lambda action=cmd: self.guard(action)).pack(side="left", padx=3)
        self.duration = tk.StringVar(value="2000")
        ttk.Label(bar, text="Loop duration (ms)").pack(side="left", padx=(20, 4))
        ttk.Entry(bar, textvariable=self.duration, width=9).pack(side="left")
        ttk.Button(bar, text="Apply", command=lambda: self.guard(self.apply_duration)).pack(side="left", padx=4)
        side = ttk.Frame(self.create)
        side.pack(side="right", fill="y", padx=(8, 0))
        ttk.Label(side, text="Layers", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        self.layers = tk.Listbox(side, bg=PANEL, fg=INK, selectbackground="#544438", width=31, height=9)
        self.layers.pack(fill="x", pady=6)
        self.layers.bind("<<ListboxSelect>>", self.inspect_layer)
        layer_bar = ttk.Frame(side)
        layer_bar.pack(fill="x")
        for name, action in (("Up", lambda: self.move_layer(-1)), ("Down", lambda: self.move_layer(1)),
                             ("Remove", self.remove_layer)):
            ttk.Button(layer_bar, text=name, command=lambda cmd=action: self.guard(cmd)).pack(side="left")
        self.fields = {}
        for key, label in (("x", "Start X"), ("y", "Start Y"), ("to_x", "Turn X"), ("to_y", "Turn Y"),
                           ("period_ms", "Actor period (ms)"), ("phase_ms", "Animation phase (ms)"), ("scale", "Pixel scale")):
            row = ttk.Frame(side)
            row.pack(fill="x", pady=3)
            ttk.Label(row, text=label).pack(side="left")
            var = tk.StringVar()
            self.fields[key] = var
            ttk.Entry(row, width=8, textvariable=var).pack(side="right")
        self.visible = tk.BooleanVar(value=True)
        ttk.Checkbutton(side, text="Visible", variable=self.visible).pack(anchor="w")
        ttk.Button(side, text="Apply layer", command=lambda: self.guard(self.apply_layer)).pack(fill="x", pady=6)
        ttk.Label(side, text="Movement: authored", foreground=ACCENT).pack(anchor="w", pady=8)
        center = ttk.Frame(self.create)
        center.pack(fill="both", expand=True)
        self.composition = tk.Canvas(center, bg=PANEL, highlightthickness=0)
        self.composition.pack(fill="both", expand=True)
        self.composition.bind("<Configure>", lambda _: self.render_active())
        self.bind_pan(self.composition, "create")
        self.controls(center, "create")

    def update_scene(self, recipe=None):
        proposed = copy.deepcopy(self.recipe if recipe is None else recipe)
        next_scene = Scene(self.library, proposed) if self.library else None
        if self.scene:
            self.scene.close()
        self.scene = next_scene
        self.recipe = proposed
        self.duration.set(str(proposed["duration_ms"]))
        selected = self.layers.curselection()
        self.layers.delete(0, "end")
        for layer in proposed["layers"]:
            asset = self.library.entries[layer["asset"]["asset_id"]]
            self.layers.insert("end", asset["name"])
        if proposed["layers"]:
            self.layers.selection_set(min(selected[0] if selected else 0, len(proposed["layers"]) - 1))
            self.inspect_layer()
        else:
            for field in self.fields.values():
                field.set("")
        self.seek(0)

    def reset_scene(self):
        if self.confirm_discard():
            self.update_scene(new_scene())
            self.saved_recipe = new_scene()

    def layer_index(self):
        selection = self.layers.curselection()
        if not selection:
            raise ValueError("Select a layer")
        return selection[0]

    def inspect_layer(self, _=None):
        if not self.layers.curselection():
            return
        layer = self.recipe["layers"][self.layer_index()]
        for key, variable in self.fields.items():
            variable.set(str(layer[key]))
        self.visible.set(layer["visible"])

    def apply_layer(self):
        index = self.layer_index()
        recipe = copy.deepcopy(self.recipe)
        recipe["layers"][index].update({key: int(var.get()) for key, var in self.fields.items()})
        recipe["layers"][index]["visible"] = self.visible.get()
        self.update_scene(recipe)
        self.layers.selection_clear(0, "end")
        self.layers.selection_set(index)
        self.inspect_layer()

    def apply_duration(self):
        recipe = copy.deepcopy(self.recipe)
        duration = int(self.duration.get())
        for layer in recipe["layers"]:
            if layer["period_ms"] == recipe["duration_ms"]:
                layer["period_ms"] = duration
        recipe["duration_ms"] = duration
        self.update_scene(recipe)

    def move_layer(self, offset):
        index = self.layer_index()
        recipe = copy.deepcopy(self.recipe)
        target = index + offset
        if 0 <= target < len(recipe["layers"]):
            recipe["layers"].insert(target, recipe["layers"].pop(index))
            self.update_scene(recipe)
            self.layers.selection_clear(0, "end")
            self.layers.selection_set(target)
            self.inspect_layer()

    def remove_layer(self):
        recipe = copy.deepcopy(self.recipe)
        recipe["layers"].pop(self.layer_index())
        self.update_scene(recipe)

    def save_project(self):
        path = filedialog.asksaveasfilename(defaultextension=".spritescene.json", filetypes=[("SpriteMine scene", "*.json")])
        if path:
            if not path.lower().endswith(".json"):
                raise ValueError("Project filename must end in .json")
            write_json(Path(path), self.recipe)
            self.saved_recipe = copy.deepcopy(self.recipe)
            self.status.set(f"Saved {path}")

    def load_project(self):
        if not self.library:
            raise ValueError("Open the source library first")
        path = filedialog.askopenfilename(filetypes=[("SpriteMine scene", "*.json")])
        if path and self.confirm_discard():
            self.update_scene(json.loads(Path(path).read_text("utf-8")))
            self.saved_recipe = copy.deepcopy(self.recipe)

    def build_export(self):
        ttk.Label(self.export, text="Export scene", font=("Segoe UI", 16, "bold")).pack(anchor="w", pady=12)
        ttk.Label(self.export, text="Export the authored scene at its full native size.").pack(anchor="w")
        for name, description in (("GIF", "Looping animation, exact indexed colors"),
                                  ("APNG", "Looping full-color animation"), ("PNG", "Still frame at the loop start")):
            row = ttk.Frame(self.export, padding=(0, 10))
            row.pack(fill="x")
            ttk.Button(row, text=f"Export {name}…", command=lambda fmt=name: self.guard(lambda: self.export_scene(fmt))).pack(side="left")
            ttk.Label(row, text=description, foreground=MUTED).pack(side="left", padx=12)
        ttk.Label(self.export, text="Each scene export includes its authored recipe and media identities.").pack(anchor="w", pady=12)

    def export_scene(self, format_name):
        if not self.library or not self.scene:
            raise ValueError("Create a scene first")
        suffix = ".gif" if format_name == "GIF" else ".png"
        path = filedialog.asksaveasfilename(defaultextension=suffix, filetypes=[(format_name, f"*{suffix}")])
        if path:
            recipe, library = copy.deepcopy(self.recipe), self.library
            # the save dialog already confirmed replacing an existing file
            self.background(lambda: export_scene(library, recipe, path, format_name, overwrite=True),
                            lambda _: self.status.set(f"Exported {path}"), "Rendering scene…")

    def change_tab(self, _=None):
        self.stop()
        self.current = 0
        self.render_active()

    def duration_active(self):
        if self.tabs.select() == str(self.explore):
            return self.media.duration if self.media else 1000
        return self.scene.duration if self.scene else 1000

    def stop(self):
        self.playing = False
        if os.name == "nt":
            import winsound
            winsound.PlaySound(None, 0)

    def toggle(self):
        if self.playing:
            self.stop()
        else:
            self.started = time.monotonic() - self.current / 1000
            self.playing = True

    def seek(self, value):
        self.current = int(value) % self.duration_active()
        self.started = time.monotonic() - self.current / 1000
        self.render_active()

    def scrub(self, which, value):
        if getattr(self, "setting_slider", False):
            return
        self.seek(int(float(value) * self.duration_active() / 1000))

    def animate(self):
        if self.playing:
            self.current = int((time.monotonic() - self.started) * 1000) % self.duration_active()
            self.render_active()
        self.root.after(40, self.animate)

    def render_active(self):
        tab = self.tabs.select()
        if tab == str(self.explore) and self.media:
            which = "explore"
            canvas, frame, slider = self.preview, self.media.frame(self.current), self.explore_slider
        elif tab == str(self.create) and self.scene:
            which = "create"
            canvas, frame, slider = self.composition, self.scene.at(self.current), self.create_slider
        else:
            return
        ratio = min(canvas.winfo_width() / frame.width, canvas.winfo_height() / frame.height)
        if self.zoom[which] != "Fit":
            ratio = int(self.zoom[which][0])
        elif ratio >= 1:
            ratio = int(ratio)
        size = (max(1, int(frame.width * ratio)), max(1, int(frame.height * ratio)))
        self.photo = ImageTk.PhotoImage(frame.resize(size, Image.Resampling.NEAREST))
        canvas.delete("all")
        canvas.create_image(canvas.winfo_width() // 2 + self.pan[which][0],
                            canvas.winfo_height() // 2 + self.pan[which][1], image=self.photo)
        self.setting_slider = True
        slider.set(self.current * 1000 / self.duration_active())
        self.setting_slider = False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path)
    parser.add_argument("--cache", type=Path, default=default_cache())
    args = parser.parse_args()
    root = tk.Tk()
    Workbench(root, args.cache, args.library)
    root.mainloop()


if __name__ == "__main__":
    main()
