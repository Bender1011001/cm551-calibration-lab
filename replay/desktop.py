"""Local file picker and trace viewer. No browser service or network connection."""
from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
from queue import Queue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox

from rom_profile import ROM_SIZE, NV_SIZE, ModelError, inspect_rom, read_local

PAPER, INK, TEAL, CLAY = "#f7f6ef", "#143531", "#046b61", "#ad421d"
DARK, GRID, SUB, FAINT = "#102e2b", "#33534e", "#506964", "#abc3bc"
MINT, PEACH, WHITE = "#8be5c0", "#ffad7b", "#fcfcf7"
LINE = "#d6dfd8"


def font(size=14, weight="normal", face="Segoe UI"):
    return (face, -size, weight)


def label(parent, text, size=14, color=INK, bold=False, face="Segoe UI", **kw):
    return tk.Label(parent, text=text, anchor="w", justify="left", padx=0, pady=0,
                    bg=parent["bg"], fg=color, font=font(size, "bold" if bold else "normal", face), **kw)


def button(parent, text, fn, bg="#e0ebe4", fg=INK):
    return tk.Button(parent, text=text, command=fn, bg=bg, fg=fg,
                     activebackground=MINT, activeforeground=INK, disabledforeground="#899d96",
                     font=font(14, "bold"), bd=0, highlightthickness=0, padx=12, pady=7,
                     cursor="hand2", relief="flat")


def value(v):
    return "—" if v is None else f"{v:,}"


def identify(run):
    family = run["inspection"]["profile"].upper()
    nv = "zero NV" if run["startup"]["config_mode"] == "synthetic zeros" else "file NV"
    q = run["scenario"]
    return f"{family}   /   {nv}   ·   pedal {q['pedal_end']}   ·   pressure {q['pressure']}   ·   {run['local_id']}"


def save_new(target, run):
    """Never replace any file, including a ROM or its configuration."""
    if target.suffix.lower() != ".json":
        raise ModelError("Use a new filename ending in .json.")
    with target.open("x", encoding="utf-8") as f:
        json.dump(run, f, indent=2)
        f.write("\n")


class Viewer:
    def __init__(self, root, rom=None, nv=None, pedal=655, pressure=460):
        self.root = root
        root.title("CM551   /   Firmware replay")
        root.configure(bg=PAPER)
        root.geometry(f"{min(1140,root.winfo_screenwidth()-32)}x{min(730,root.winfo_screenheight()-76)}")
        root.minsize(950, 644)
        self.rom = self.nv = self.info = self.run = self.pinned = None
        self.busy = False
        self.selection = -1
        self.queue = Queue()
        self.controls = []

        head = tk.Frame(root, bg=PAPER)
        head.pack(fill="x", padx=26, pady=(17, 11))
        label(head, "CM551", 31, INK, True, "Georgia").pack(side="left")
        label(head, "   /   Firmware replay", 24, SUB, False, "Georgia").pack(side="left")
        label(head, "OFFLINE     /     CPU32", 14, TEAL, True, "Consolas").pack(side="right", pady=7)
        tk.Frame(root, height=1, bg=LINE).pack(fill="x")
        foot = tk.Frame(root, bg=PAPER)
        foot.pack(side="bottom", fill="x", padx=26, pady=(8, 12))
        self.status = label(foot, "Choose a raw ROM to identify the application.", 14, SUB, wraplength=880)
        self.status.pack(side="left", anchor="w")
        self.save = button(foot, "Save run", self.save_result)
        self.save.pack(side="right")
        self.save.config(state="disabled")
        body = tk.Frame(root, bg=PAPER)
        body.pack(fill="both", expand=True, padx=26, pady=(14, 0))
        left = tk.Frame(body, bg=PAPER, width=288)
        left.pack(side="left", fill="y", padx=(0, 24))
        left.pack_propagate(False)
        label(left, "01    /    APPLICATION", 14, TEAL, True, "Consolas").pack(fill="x")
        files = tk.Frame(left, bg=PAPER)
        files.pack(fill="x", pady=(10, 5))
        for text, kind in (("Choose ROM…", "rom"), ("Add NV…", "nv")):
            b = button(files, text, lambda k=kind: self.choose(k))
            b.pack(side="left", padx=(0, 7))
            self.controls.append(b)
        self.clear_nv = button(files, "×", self.unset_nv)
        self.clear_nv.pack(side="right")
        self.controls.append(self.clear_nv)
        self.main_label = label(left, "262,144-byte raw binary", 16, INK, True)
        self.main_label.pack(fill="x", pady=(3, 0))
        self.file_label = label(left, "J90268.04 or SW4 code layout", 13, SUB)
        self.file_label.pack(fill="x")
        self.config_label = label(left, "", 13, CLAY, wraplength=285)
        self.config_label.pack(fill="x", pady=(6, 4))
        self.unset_nv()
        self.controls[1].config(state="disabled")
        tk.Frame(left, height=1, bg=LINE).pack(fill="x", pady=(6, 10))
        label(left, "02    /    SIMULATED INPUTS", 14, TEAL, True, "Consolas").pack(fill="x")
        self.pedal = self.slider(left, "Final pedal", pedal)
        self.pressure = self.slider(left, "Pressure", pressure)
        row = tk.Frame(left, bg=PAPER)
        row.pack(fill="x", pady=(2, 8))
        for name, limit in (("Hold 397", 397), ("Ramp to 655", 655)):
            b = button(row, name, lambda v=limit: self.pedal.set(v))
            b.pack(side="left", padx=(0, 8))
            self.controls.append(b)
        label(left, "Raw ADC counts. Pressure stays fixed after warmup. Pump feedback and timer edges are modeled.",
              13, SUB, wraplength=284).pack(fill="x")
        actions = tk.Frame(left, bg=PAPER)
        actions.pack(fill="x", side="bottom")
        self.go = button(actions, "Run firmware   →", self.start, TEAL, WHITE)
        self.go.pack(fill="x", pady=(5, 0))
        self.go.config(state="disabled")
        self.pin = button(actions, "Pin as baseline", self.toggle_pin)
        self.pin.pack(fill="x", pady=(6, 0))
        self.pin.config(state="disabled")
        self.controls.extend([self.pedal, self.pressure])
        self.plot = tk.Canvas(body, bg=DARK, highlightthickness=0, takefocus=True)
        self.plot.pack(side="left", fill="both", expand=True)
        self.plot.bind("<Configure>", self.draw)
        self.plot.bind("<Motion>", self.hover)
        self.plot.bind("<Button-1>", lambda e: self.plot.focus_set())
        for key, step in (("Left", -1), ("Right", 1)):
            self.plot.bind("<" + key + ">", lambda e, d=step: self.step(d))
        self.root.bind("<Configure>", self.resize, add="+")
        if rom:
            self.load("rom", rom)
        if nv:
            self.load("nv", nv)

    def resize(self, event):
        if event.widget is self.root:
            self.status.configure(wraplength=event.width - 170)

    def slider(self, parent, name, initial):
        row = tk.Frame(parent, bg=PAPER)
        row.pack(fill="x", pady=(7, 0))
        label(row, name, 14, INK, True).pack(side="left")
        var = tk.IntVar(value=initial)
        label(row, "", 16, TEAL, True, "Consolas", textvariable=var).pack(side="right")
        bar = tk.Scale(parent, from_=0, to=1023, showvalue=False, orient="horizontal",
                       bg=PAPER, troughcolor=LINE, activebackground=TEAL, width=12,
                       sliderlength=22, relief="flat", bd=1, highlightthickness=1,
                       highlightbackground=PAPER, variable=var, takefocus=True)
        bar.pack(fill="x", pady=(2, 0))
        bar.variable = var
        var.trace_add("write", lambda *_: self.invalidate("Inputs changed. Run again to update the trace."))
        return bar

    def notice(self, text, error=False):
        self.status.config(text=text, fg=CLAY if error else SUB)

    def invalidate(self, message):
        self.run = None
        if hasattr(self, "plot"):
            self.go.config(state="normal" if self.rom and not self.busy else "disabled")
            self.save.config(state="disabled")
            self.pin.config(state="normal" if self.pinned else "disabled")
            self.notice(message)
            self.draw()

    def unset_nv(self):
        self.nv = None
        self.config_label.config(text="No NV file. Using synthetic zeros.\nThis can change the commands.", fg=CLAY)
        self.clear_nv.config(state="disabled")
        self.invalidate("Optional NV removed. The next run will use synthetic configuration.")

    def choose(self, kind):
        chosen = filedialog.askopenfilename(parent=self.root, title="Open a local " + kind.upper(),
                                            filetypes=[("Binary", "*.bin *.rom"), ("All files", "*")])
        if chosen:
            self.load(kind, Path(chosen))

    def load(self, kind, path):
        if kind == "rom":
            self.rom = self.info = None
            self.controls[1].config(state="disabled")
            self.main_label.config(text="Unsupported ROM")
            self.file_label.config(text="Check format and application")
            self.unset_nv()
        else:
            self.unset_nv()
        try:
            if kind == "rom":
                data = read_local(path, ROM_SIZE, "ROM")
                self.info = inspect_rom(data)
                if not self.info.profile:
                    raise ModelError(self.info.reason)
                self.rom = data
                self.controls[1].config(state="normal")
                self.main_label.config(text=self.info.profile.label)
                self.file_label.config(text=f"Entry {self.info.profile.entry:#x}   /   code matched")
                self.invalidate("Code recognized. Add a matching NV file if available, or run with synthetic zeros.")
            else:
                if not self.rom:
                    raise ModelError("Choose a compatible ROM before adding a configuration.")
                self.nv = read_local(path, NV_SIZE, "configuration")
                self.config_label.config(text="NV file loaded  /  4,096 bytes\nPairing with this ROM is unverified.", fg=SUB)
                self.clear_nv.config(state="normal")
                self.invalidate("Configuration loaded. A fresh controller will start on each run.")
        except (OSError, ValueError) as exc:
            self.invalidate("")
            self.notice(str(exc), True)

    def start(self):
        if self.busy or self.rom is None:
            return
        self.busy = True
        self.invalidate("Running the application and checking interrupt returns…")
        for item in self.controls + [self.pin]:
            item.config(state="disabled")
        params = (self.rom, self.nv, self.pedal.get(), self.pressure.get())

        def worker():
            try:
                from firmware import execute
                self.queue.put((execute(*params), None))
            except Exception as exc:
                self.queue.put((None, str(exc) or type(exc).__name__))

        Thread(target=worker, daemon=True).start()
        self.root.after(60, self.poll)

    def poll(self):
        if self.queue.empty():
            self.root.after(60, self.poll)
            return
        self.run, error = self.queue.get()
        self.busy = False
        for item in self.controls + [self.go]:
            item.config(state="normal")
        self.clear_nv.config(state="normal" if self.nv is not None else "disabled")
        self.pin.config(state="normal" if self.run or self.pinned else "disabled")
        if self.run:
            self.run["local_id"] = sha256(self.rom + (self.nv or b"")).hexdigest()[:7]
            self.save.config(state="normal")
            self.selection = len(self.run["samples"]) - 1
            e = self.run["execution"]
            self.notice(f"{e['total_instructions']:,} instructions    /    {e['returns']:,} interrupt returns    /    "
                        f"{e['submitted']} of {e['messages']} commands including warmup")
        else:
            self.notice(error, True)
        self.draw()

    def toggle_pin(self):
        self.pinned = None if self.pinned else self.run
        self.pin.config(text="Clear baseline" if self.pinned else "Pin as baseline",
                        state="normal" if self.pinned or self.run else "disabled")
        self.draw()

    def save_result(self):
        if not self.run:
            return
        target = filedialog.asksaveasfilename(parent=self.root, title="Save numeric trace in a NEW file",
                                               defaultextension=".json", filetypes=[("JSON", "*.json")])
        if target:
            try:
                save_new(Path(target), {k: v for k, v in self.run.items() if k != "local_id"})
                self.notice("Saved the current numeric trace. Firmware and configuration bytes are excluded.")
            except FileExistsError:
                messagebox.showerror("Choose another name", "This file exists. Save to a new name.")
            except (OSError, ValueError) as exc:
                messagebox.showerror("Save failed", str(exc))

    def hover(self, event):
        if not self.run:
            return
        width = self.plot.winfo_width()
        if not (117 <= event.x <= width - 26):
            return
        rows = self.run["samples"]
        tick = rows[0]["tick"] + (event.x - 117) / (width - 143) * (rows[-1]["tick"] - rows[0]["tick"])
        choice = min(range(len(rows)), key=lambda i: abs(rows[i]["tick"] - tick))
        self.step(choice - self.selection)

    def step(self, delta):
        if self.run:
            self.selection = min(len(self.run["samples"]) - 1, max(0, self.selection + delta))
            self.draw()

    def draw(self, event=None):
        p = self.plot
        p.delete("all")
        w, h = p.winfo_width(), p.winfo_height()
        if w < 100 or h < 100:
            return

        def text(x, y, s, size=14, color=WHITE, face="Segoe UI", bold=False, anchor="w", **kw):
            p.create_text(x, y, text=s, anchor=anchor, fill=color,
                          font=font(size, "bold" if bold else "normal", face), **kw)

        def rule(y):
            p.create_line(25, y, w-25, y, fill=GRID)

        text(25, 27, "03    /    COMMAND TRACE", 14, MINT, "Consolas", True)
        text(w-25, 27, "RAW COUNTS", 13, FAINT, "Consolas", anchor="e")
        rule(50)
        if not self.run:
            title = "Running firmware…" if self.busy else ("Ready to run" if self.rom else "Bring your own firmware")
            text(25, 93, title, 27, WHITE, "Georgia", True)
            if self.rom:
                a = self.info.fields
                expl = (f"{a['label']}    /    {a['application_bytes']:,} application bytes\n"
                        f"Entry {a['entry']}    /    Calibration starts at {a['calibration_start']}")
            else:
                expl = ("Choose a CM551 ROM on this computer. The runner checks the application layout "
                        "before executing any instructions. Files stay local.")
            text(26, 123, expl, 15, FAINT, anchor="nw", width=w-55)
            for i, (key, msg) in enumerate((
                    ("01", "Start the application and verify the interrupt table."),
                    ("02", "Warm up the scheduler for 320 ticks."),
                    ("03", "Read fuel and timing from the virtual pump mailbox."))):
                y = 210 + i * 48
                rule(y-23)
                text(26, y, key, 15, MINT, "Consolas", True)
                text(68, y, msg, 15)
            if self.pinned:
                text(25, h-78, "Pinned   /   " + identify(self.pinned), 14, PEACH)
            rule(h-56)
            text(25, h-29, "Application replay only. No connection to a vehicle.", 14, FAINT)
            return
        rows = self.run["samples"]
        base = self.pinned["samples"] if self.pinned else None
        i = self.selection
        now = rows[i]
        text(25, 74, "Run", 14, WHITE, bold=True)
        text(115, 74, identify(self.run), 14, WHITE)
        text(25, 99, "Baseline", 14, FAINT, bold=True)
        text(115, 99, identify(self.pinned) if base else "Pin this run to compare a second test.", 14, FAINT)
        if base:
            p.create_line(w-60, 99, w-26, 99, fill=FAINT, width=2, dash=(5, 4))
        text(25, 136, f"TICK   {now['tick']}", 14, MINT, "Consolas", True)
        text(w-25, 136, f"Pedal  {now['pedal_adc']}      Pressure  {now['pressure_adc']}      Mode  {now['mode']}",
             14, WHITE, "Consolas", anchor="e")
        start, end = 117, w-26
        span = rows[-1]["tick"] - rows[0]["tick"]

        def x(r):
            return start + (end-start) * (r["tick"] - rows[0]["tick"]) / span

        height = (h-229) / 3
        for band, (key, name, ink) in enumerate((("fuel", "Fuel", MINT), ("timing", "Timing", PEACH),
                                                 ("selected_load", "Load", "#bad8fa"))):
            top = 162 + band * height
            bottom = top + height - 21
            values = [r[key] for r in rows + (base or []) if r[key] is not None]
            lo, hi = (min(values), max(values)) if values else (0, 1)
            text(25, top + 6, name, 14, FAINT, bold=True)
            text(25, top + 30, value(now[key]), 23, ink, "Consolas", True)
            if base:
                b = base[i][key]
                diff = now[key] - b if b is not None and now[key] is not None else None
                text(25, top + 52, "Δ " + (f"{diff:+,}" if diff is not None else "—"), 13, FAINT, "Consolas")
            p.create_line(start, top-3, end, top-3, fill=GRID)
            p.create_line(start, bottom+3, end, bottom+3, fill=GRID)

            def y(v):
                return bottom - (bottom-top) * ((v-lo)/(hi-lo) if hi > lo else .5)

            def series(points, color, dash=None):
                last = None
                for r in points:
                    if r[key] is None:
                        last = None
                        continue
                    at = (x(r), y(r[key]))
                    if last is not None:
                        p.create_line(*last, at[0], last[1], *at, fill=color, dash=dash,
                                      width=2 if dash else 2.5)
                    last = at

            if base:
                series(base, FAINT, (4, 3))
            series(rows, ink)
            p.create_line(x(now), top-5, x(now), bottom+5, fill=WHITE)
            if now[key] is not None:
                a, b = x(now), y(now[key])
                p.create_oval(a-4, b-4, a+4, b+4, fill=ink, outline=DARK, width=2)
            else:
                text(x(now), (top+bottom)/2, "×", 18, PEACH, bold=True)
        text(start, h-73, "321", 13, FAINT, "Consolas")
        text(end, h-73, "447", 13, FAINT, "Consolas", anchor="e")
        text((start+end)/2, h-73, "Scheduler tick", 13, FAINT, anchor="center")
        rule(h-51)
        note = "Move over the trace or use ← →. Each row has its own scale."
        if not now["submitted"]:
            note = "No fresh pump command at this tick. The dash means unavailable."
        text(25, h-27, note, 14, FAINT)


def launch(rom=None, nv=None, pedal=655, pressure=460):
    root = tk.Tk()
    Viewer(root, rom, nv, pedal, pressure)
    root.mainloop()
    return 0
