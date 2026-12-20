"""Native companion interface. All service work is serialized off the Tk thread.

Importing this module does not inspect devices or construct a window.
"""
from __future__ import annotations

import colorsys
import copy
import datetime as dt
import json
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

import protocol


BG = "#111820"
PANEL = "#19232e"
INSET = "#0d141c"
TEXT = "#edf3f8"
MUTED = "#99adbf"
ACCENT = "#72dfc2"
BLUE = "#80b8ff"
AMBER = "#f4c27b"
RED = "#ff9c9c"
LINE = "#2b3a49"


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _stamp(value):
    if not value:
        return "No timestamp"
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            return parsed.astimezone().strftime("%d %b %Y · %H:%M:%S %Z")
    except (ValueError, TypeError):
        pass
    return str(value)


class CompanionApp:
    """Construct with a service (a fake is sufficient); the caller owns mainloop."""

    def __init__(self, root, service):
        self.root = root
        self.service = service
        self.demo = bool(getattr(service, "demo", False))
        self._closed = False
        self._stop = threading.Event()
        self._work = queue.Queue()
        self._results = queue.Queue()
        self._pending = {}
        self._after_ids = set()
        self._plans = {}
        self._plan_widgets = {}
        self._devices = {}
        self._profiles = {}
        self._draft = {}
        self._events = []
        self._observations = []
        self._local_activity = []
        self._activity_rows = {}
        self._phase = 0.0
        self._animation_scheduled = False
        self._key_labels = {
            int(code): f"{name}  ·  {int(code):02X}"
            for code, name in sorted(protocol.KEYS.items())
        }
        self._key_codes = {label: code for code, label in self._key_labels.items()}
        self._key_choices = tuple(self._key_codes)
        self.root.title("GK10 Companion")
        self.root.geometry("1180x820")
        self.root.minsize(1000, 700)
        self.root.configure(background=BG)
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self._style()
        self._build()
        self.worker = threading.Thread(target=self._worker, name="companion-service", daemon=True)
        self.worker.start()
        self._schedule(60, self._drain_results)
        # These methods are local storage reads. Startup never enumerates devices.
        self._refresh_history()
        self._refresh_profiles()
        self._refresh_activity()

    def _style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        self.root.option_add("*Font", "{Segoe UI} 10")
        self.root.option_add("*TCombobox*Listbox.background", PANEL)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", "#35556a")
        style.configure(".", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Card.TLabel", background=PANEL, foreground=TEXT)
        style.configure("CardMuted.TLabel", background=PANEL, foreground=MUTED)
        style.configure("Title.TLabel", font=("Segoe UI Semibold", 23), foreground=TEXT)
        style.configure("Subtitle.TLabel", foreground=MUTED, font=("Segoe UI", 10))
        style.configure("Section.TLabel", font=("Segoe UI Semibold", 14))
        style.configure("Metric.TLabel", font=("Segoe UI Semibold", 27), background=PANEL)
        style.configure("Badge.TLabel", background="#243d3b", foreground=ACCENT, padding=(10, 5))
        style.configure("Warn.TLabel", foreground=AMBER)
        style.configure("TButton", padding=(12, 8), background="#2b3d4e", foreground=TEXT, borderwidth=0)
        style.map("TButton", background=[("active", "#3a5267"), ("disabled", "#1d2a36")],
                  foreground=[("disabled", "#667b8d")])
        style.configure("Accent.TButton", background=ACCENT, foreground="#122621")
        style.map("Accent.TButton", background=[("active", "#a1efd9"), ("disabled", "#304c46")],
                  foreground=[("disabled", "#839b94")])
        style.configure("TCheckbutton", padding=(0, 5), background=BG, foreground=TEXT)
        style.map("TCheckbutton", background=[("active", BG)])
        style.configure("TEntry", fieldbackground=INSET, foreground=TEXT, padding=7,
                        bordercolor=LINE, insertcolor=TEXT)
        style.configure("TCombobox", fieldbackground=INSET, foreground=TEXT, padding=6,
                        arrowcolor=MUTED, background=PANEL, bordercolor=LINE)
        style.map("TCombobox", fieldbackground=[("readonly", INSET)],
                  foreground=[("readonly", TEXT)], selectbackground=[("readonly", INSET)],
                  selectforeground=[("readonly", TEXT)])
        style.configure("TSpinbox", fieldbackground=INSET, foreground=TEXT, padding=6,
                        arrowcolor=MUTED, background=PANEL, bordercolor=LINE)
        style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 8, 0, 0))
        style.configure("TNotebook.Tab", background=BG, foreground=MUTED, padding=(16, 10), borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", PANEL)],
                  foreground=[("selected", ACCENT), ("active", TEXT)])
        style.configure("TLabelframe", background=BG, bordercolor=LINE, borderwidth=1)
        style.configure("TLabelframe.Label", foreground=MUTED, background=BG,
                        font=("Segoe UI Semibold", 10))
        style.configure("Treeview", background=INSET, fieldbackground=INSET,
                        foreground=TEXT, borderwidth=0, rowheight=28)
        style.configure("Treeview.Heading", background=PANEL, foreground=MUTED,
                        font=("Segoe UI Semibold", 9), padding=7)
        style.map("Treeview", background=[("selected", "#2a4d5b")], foreground=[("selected", TEXT)])
        style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=INSET, borderwidth=0)
        style.configure("TSeparator", background=LINE)

    def _build(self):
        outer = ttk.Frame(self.root, padding=(24, 18, 24, 12))
        outer.pack(fill="both", expand=True)
        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, text="GK10", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="COMPANION", foreground=ACCENT,
                  font=("Segoe UI", 11)).pack(side="left", padx=(12, 0), pady=(7, 0))
        ttk.Label(header, text="DEMO SESSION" if self.demo else "LOCAL WORKBENCH",
                  style="Badge.TLabel").pack(side="right")
        ttk.Label(outer, text="Observe the keyboard. Preview changes. Keep your own profiles.",
                  style="Subtitle.TLabel").pack(anchor="w", pady=(3, 16))

        connection = ttk.Frame(outer)
        connection.pack(fill="x")
        ttk.Label(connection, text="WRITE TARGET", foreground=MUTED,
                  font=("Segoe UI Semibold", 9)).pack(side="left", padx=(0, 10))
        self.device_var = tk.StringVar(value="No device selected")
        self.device_combo = ttk.Combobox(connection, textvariable=self.device_var,
                                         values=("No device selected",), state="readonly", width=43)
        self.device_combo.pack(side="left", fill="x", expand=True)
        self.device_combo.bind("<<ComboboxSelected>>", lambda _e: self._invalidate_all())
        self.discover_button = ttk.Button(connection, text="Discover USB / receiver", command=self._discover)
        self.discover_button.pack(side="left", padx=(8, 16))
        self.experimental_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(connection, text="Allow experimental writes", variable=self.experimental_var).pack(side="left")
        ttk.Label(outer, text="Discovery is manual. Settings have no verified acknowledgement or readback.",
                  style="Muted.TLabel").pack(anchor="w", pady=(6, 4))
        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill="both", expand=True, pady=(2, 12))
        self.tabs = {}
        self._page_canvases = {}
        builders = [("Dashboard", self._dashboard), ("Keys", self._keys), ("Macros", self._macros),
                    ("Lighting", self._lighting), ("Power", self._power),
                    ("Firmware Lab", self._firmware), ("Profiles", self._profiles_tab),
                    ("Activity", self._activity)]
        for name, builder in builders:
            tab = ttk.Frame(self.notebook)
            self.tabs[name] = tab
            self.notebook.add(tab, text=name)
            canvas = tk.Canvas(tab, background=BG, highlightthickness=0)
            scroll = ttk.Scrollbar(tab, orient="vertical", command=canvas.yview)
            canvas.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            canvas.pack(side="left", fill="both", expand=True)
            page = ttk.Frame(canvas, padding=(16, 16, 16, 10))
            window = canvas.create_window((0, 0), window=page, anchor="nw")
            def resize(_event=None, c=canvas, p=page, w=window):
                c.itemconfigure(w, width=max(1, c.winfo_width()),
                                height=max(c.winfo_height(), p.winfo_reqheight()))
                c.configure(scrollregion=c.bbox("all"))
            canvas.bind("<Configure>", resize)
            page.bind("<Configure>", resize)
            self._page_canvases[str(tab)] = canvas
            builder(page)
        self.root.bind("<MouseWheel>", self._page_wheel, add="+")
        ttk.Separator(outer).pack(fill="x")
        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=(8, 0))
        self.status_var = tk.StringVar(value="Ready · no device access at startup")
        self.status_label = ttk.Label(footer, textvariable=self.status_var, style="Muted.TLabel", wraplength=800)
        self.status_label.pack(side="left", fill="x", expand=True)
        self.draft_var = tk.StringVar(value="0 staged sections")
        ttk.Label(footer, textvariable=self.draft_var, foreground=ACCENT).pack(side="right", padx=(10, 0))

    def _heading(self, parent, title, subtitle):
        ttk.Label(parent, text=title, style="Section.TLabel").pack(anchor="w")
        ttk.Label(parent, text=subtitle, style="Muted.TLabel", wraplength=1000).pack(anchor="w", pady=(3, 12))

    def _page_wheel(self, event):
        if isinstance(event.widget, (tk.Text, ttk.Treeview, ttk.Combobox, ttk.Spinbox)):
            return
        canvas = self._page_canvases.get(self.notebook.select())
        if canvas is not None and event.delta:
            canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _columns(self, parent, left_weight=1, right_weight=1):
        wrap = ttk.Frame(parent)
        wrap.pack(fill="both", expand=True)
        wrap.columnconfigure(0, weight=left_weight, uniform="content")
        wrap.columnconfigure(1, weight=right_weight, uniform="content")
        wrap.rowconfigure(0, weight=1)
        left, right = ttk.Frame(wrap), ttk.Frame(wrap)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 18))
        right.grid(row=0, column=1, sticky="nsew")
        return left, right

    def _combo(self, parent, label, variable, values, width=25):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text=label, width=15).pack(side="left")
        widget = ttk.Combobox(row, textvariable=variable, values=values, state="readonly", width=width)
        widget.pack(side="left", fill="x", expand=True)
        return widget

    def _spin(self, parent, label, variable, low, high):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text=label, width=15).pack(side="left")
        spin = ttk.Spinbox(row, textvariable=variable, from_=low, to=high, width=10)
        spin.pack(side="left")
        return spin

    def _text(self, parent, height=10):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        text = tk.Text(frame, background=INSET, foreground=TEXT, insertbackground=TEXT,
                       selectbackground="#315166", relief="flat", borderwidth=0,
                       font=("Consolas", 10), padx=12, pady=10, wrap="word", height=height)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.configure(state="disabled")
        return text

    @staticmethod
    def _set_text(widget, value):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def _tree(self, parent, columns, height=5):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings", height=height)
        for key, title, width in columns:
            tree.heading(key, text=title)
            tree.column(key, width=width, minwidth=45, stretch=True)
        bar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        return tree

    def _watch(self, key, *variables):
        for variable in variables:
            variable.trace_add("write", lambda *_args, k=key: self._invalidate(k))

    def _plan_panel(self, parent, key):
        box = ttk.LabelFrame(parent, text="REPORT PREVIEW", padding=12)
        box.pack(fill="both", expand=True)
        title = tk.StringVar(value="Nothing queued for the keyboard")
        ttk.Label(box, textvariable=title, foreground=ACCENT, wraplength=460).pack(anchor="w", pady=(0, 8))
        text = self._text(box, height=12)
        self._set_text(text, "Choose settings, then Preview reports.\n\nThe preview shows the exact normal configuration reports. Sending requires a selected USB/receiver target and a separate Apply click.")
        self._plan_widgets[key] = (title, text)

    def _action_controls(self, parent, action, getter, key, prefix=""):
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(12, 6))
        ttk.Button(bar, text=prefix + "Preview", command=lambda: self._preview(action, getter, key)).pack(side="left")
        ttk.Button(bar, text="Apply to selected device", style="Accent.TButton",
                   command=lambda: self._apply(action, getter, key)).pack(side="left", padx=7)
        ttk.Button(parent, text="Stage in local profile", command=lambda: self._stage(action, getter, key)).pack(anchor="w", pady=(0, 8))

    def _dashboard(self, parent):
        self._heading(parent, "A clear view of your keyboard", "Live reads run only when you request them. Target percentage and raw sensor units are separate measurements.")
        cards = ttk.Frame(parent)
        cards.pack(fill="x", pady=(0, 12))
        self.metrics = {}
        for index, (key, label, default) in enumerate([
                ("reported_percent", "REPORTED BATTERY", "—"), ("target_percent", "FIRMWARE TARGET", "—"),
                ("sensor_sample", "SENSOR · RAW UNITS", "—"), ("source", "OBSERVATION SOURCE", "—")]):
            cards.columnconfigure(index, weight=1, uniform="metrics")
            card = ttk.Frame(cards, style="Card.TFrame", padding=(15, 12))
            card.grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else 8, 0))
            ttk.Label(card, text=label, style="CardMuted.TLabel", font=("Segoe UI Semibold", 9)).pack(anchor="w")
            var = tk.StringVar(value=default)
            ttk.Label(card, textvariable=var, style="Metric.TLabel" if key != "source" else "Card.TLabel",
                      font=("Segoe UI Semibold", 24 if key != "source" else 20)).pack(anchor="w", pady=(4, 0))
            self.metrics[key] = var
        self.observation_var = tk.StringVar(value="Loading local observations…")
        ttk.Label(parent, textvariable=self.observation_var, style="Muted.TLabel").pack(anchor="w")
        controls = ttk.Frame(parent)
        controls.pack(fill="x", pady=(10, 8))
        self.bt_var = tk.BooleanVar(value=False)
        self.unplugged_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(controls, text="Keyboard is in Bluetooth mode", variable=self.bt_var).pack(side="left")
        ttk.Checkbutton(controls, text="USB is unplugged", variable=self.unplugged_var).pack(side="left", padx=(10, 15))
        self.bt_button = ttk.Button(controls, text="Read Bluetooth once", style="Accent.TButton", command=self._read_bt)
        self.bt_button.pack(side="left")
        self.usb_button = ttk.Button(controls, text="Read USB status", command=self._read_usb)
        self.usb_button.pack(side="left", padx=7)
        self.dashboard_warning = tk.StringVar(value="A sensor sample is not pack voltage. Fragmented snapshots are not coherent averages.")
        ttk.Label(parent, textvariable=self.dashboard_warning, style="Warn.TLabel", wraplength=1000).pack(anchor="w", pady=(0, 8))
        self.chart = tk.Canvas(parent, background=INSET, highlightthickness=0, height=165)
        self.chart.pack(fill="both", expand=True, pady=(0, 8))
        self.chart.bind("<Configure>", lambda _e: self._draw_chart())
        history_header = ttk.Frame(parent)
        history_header.pack(fill="x", pady=(0, 5))
        ttk.Label(history_header, text="OBSERVATION HISTORY", foreground=MUTED,
                  font=("Segoe UI Semibold", 9)).pack(side="left")
        ttk.Button(history_header, text="Refresh local history", command=self._refresh_history).pack(side="right")
        self.history_tree = self._tree(parent, [("time", "Time", 220), ("source", "Source", 80),
                    ("reported", "Reported %", 90), ("target", "Target %", 90), ("sensor", "Sensor raw", 100)], height=3)

    def _keys(self, parent):
        self._heading(parent, "Key mappings", "Choose firmware-supported HID usages. Bank 1 mappings are established; Bank 2 remains experimental.")
        left, right = self._columns(parent)
        self.key_bank = tk.StringVar(value="1")
        self.key_source = tk.StringVar(value=self._key_labels.get(4, self._key_choices[0]))
        self.key_destination = tk.StringVar(value=self._key_labels.get(5, self._key_choices[0]))
        self._combo(left, "Mapping bank", self.key_bank, ("1", "2"))
        self._combo(left, "Source key", self.key_source, self._key_choices)
        self._combo(left, "Destination", self.key_destination, self._key_choices)
        self._action_controls(left, "remap", self._mapping_values, "keys")
        ttk.Button(left, text="Preview restoring source key", command=lambda: self._preview(
            "restore_remap", self._restore_values, "keys")).pack(anchor="w", pady=(4, 5))
        ttk.Button(left, text="Apply previewed restore", command=lambda: self._apply(
            "restore_remap", self._restore_values, "keys")).pack(anchor="w", pady=(0, 12))
        ttk.Label(left, text="STAGED MAPPINGS · LOCAL ONLY", foreground=MUTED,
                  font=("Segoe UI Semibold", 9)).pack(anchor="w", pady=(8, 6))
        self.mapping_tree = self._tree(left, [("bank", "Bank", 45), ("source", "Source", 120),
                                               ("destination", "Destination", 120)], height=4)
        ttk.Button(left, text="Remove selected staged mapping", command=self._remove_mapping).pack(anchor="w", pady=(8, 0))
        self.mapping_tree.bind("<Double-1>", lambda _e: self._edit_mapping())
        self._plan_panel(right, "keys")
        self._watch("keys", self.key_bank, self.key_source, self.key_destination)

    def _mapping_values(self):
        return {"bank": int(self.key_bank.get()), "source": self._code(self.key_source),
                "destination": self._code(self.key_destination)}

    def _restore_values(self):
        return {"bank": int(self.key_bank.get()), "source": self._code(self.key_source)}

    def _code(self, variable):
        value = variable.get()
        if value not in self._key_codes:
            raise ValueError("Choose a supported key from the list.")
        return self._key_codes[value]

    def _macros(self, parent):
        self._heading(parent, "Balanced macros", "Build up to 60 key events. Each key down needs a matching key up. Macro writes are experimental.")
        left, right = self._columns(parent)
        self.macro_bank = tk.StringVar(value="1")
        self.macro_trigger = tk.StringVar(value=self._key_labels.get(58, self._key_choices[0]))
        self.macro_repeats = tk.StringVar(value="1")
        self.macro_key = tk.StringVar(value=self._key_labels.get(4, self._key_choices[0]))
        self.macro_delay = tk.StringVar(value="50")
        self._combo(left, "Macro bank", self.macro_bank, ("1", "2"))
        self._combo(left, "Trigger key", self.macro_trigger, self._key_choices)
        self._spin(left, "Repeat count", self.macro_repeats, 1, 255)
        ttk.Separator(left).pack(fill="x", pady=8)
        self._combo(left, "Event key", self.macro_key, self._key_choices)
        self._spin(left, "Delay (ms)", self.macro_delay, 0, 31000)
        bar = ttk.Frame(left)
        bar.pack(fill="x", pady=7)
        ttk.Button(bar, text="Add tap ↓ ↑", command=lambda: self._add_events("tap")).pack(side="left")
        ttk.Button(bar, text="Key down", command=lambda: self._add_events("down")).pack(side="left", padx=5)
        ttk.Button(bar, text="Key up", command=lambda: self._add_events("up")).pack(side="left")
        self.event_tree = self._tree(left, [("index", "#", 30), ("type", "Event", 65),
                                          ("key", "Key", 150), ("delay", "Delay ms", 65)], height=4)
        editbar = ttk.Frame(left)
        editbar.pack(fill="x", pady=5)
        ttk.Button(editbar, text="Remove event", command=self._remove_event).pack(side="left")
        ttk.Button(editbar, text="Clear", command=self._clear_events).pack(side="left", padx=5)
        self.event_count = tk.StringVar(value="0 / 60 events · empty")
        ttk.Label(editbar, textvariable=self.event_count, style="Muted.TLabel").pack(side="right")
        self._action_controls(left, "macro", self._macro_values, "macros")
        self._plan_panel(right, "macros")
        self._watch("macros", self.macro_bank, self.macro_trigger, self.macro_repeats)

    def _macro_values(self):
        return {"bank": int(self.macro_bank.get()), "trigger": self._code(self.macro_trigger),
                "repeats": int(self.macro_repeats.get()), "events": copy.deepcopy(self._events)}

    def _add_events(self, kind):
        try:
            count = 2 if kind == "tap" else 1
            if len(self._events) + count > 60:
                raise ValueError("A macro can contain at most 60 events.")
            hid = self._code(self.macro_key)
            delay = int(self.macro_delay.get())
            if not 0 <= delay <= 31000:
                raise ValueError("Event delay must be between 0 and 31,000 ms. Firmware timing is quantized.")
            for release in ([False, True] if kind == "tap" else [kind == "up"]):
                self._events.append({"hid": hid, "release": release, "delay_ms": delay})
            self._render_events()
        except (ValueError, TypeError) as exc:
            self._error(str(exc))

    def _remove_event(self):
        selection = self.event_tree.selection()
        if selection:
            self._events.pop(int(selection[0]))
            self._render_events()

    def _clear_events(self):
        self._events = []
        self._render_events()

    def _render_events(self):
        self.event_tree.delete(*self.event_tree.get_children())
        pressed = set()
        balanced = True
        for index, event in enumerate(self._events):
            hid, release = event["hid"], event["release"]
            if release:
                if hid not in pressed:
                    balanced = False
                pressed.discard(hid)
            else:
                if hid in pressed:
                    balanced = False
                pressed.add(hid)
            self.event_tree.insert("", "end", iid=str(index), values=(index + 1, "UP" if release else "DOWN",
                      self._key_labels.get(hid, f"HID {hid}"), event["delay_ms"]))
        state = "balanced" if self._events and balanced and not pressed else "needs matching events" if self._events else "empty"
        self.event_count.set(f"{len(self._events)} / 60 events · {state}")
        self._invalidate("macros")

    def _lighting(self, parent):
        self._heading(parent, "Lighting studio", "Preview an eight-slot color concept on screen. Native lighting uses the keyboard’s existing mode IDs.")
        left, right = self._columns(parent)
        self.light_profile = tk.StringVar(value="1")
        self.light_mode = tk.StringVar(value="0")
        self.light_brightness = tk.StringVar(value="3")
        self.light_speed = tk.StringVar(value="2")
        self.light_color = tk.StringVar(value="0")
        for name, var, values in [("Native profile", self.light_profile, tuple(map(str, range(1, 4)))),
                                  ("Mode ID", self.light_mode, tuple(map(str, range(13)))),
                                  ("Brightness", self.light_brightness, tuple(map(str, range(5)))),
                                  ("Speed", self.light_speed, tuple(map(str, range(5)))),
                                  ("Color ID", self.light_color, tuple(map(str, range(8))))]:
            self._combo(left, name, var, values)
        self._action_controls(left, "lighting", self._lighting_values, "lighting")
        ttk.Label(left, text="NATIVE SETTINGS · EXPERIMENTAL", foreground=AMBER,
                  font=("Segoe UI Semibold", 9)).pack(anchor="w", pady=(8, 5))
        ttk.Label(left, text="Profile selection may change lighting. Report previews disclose this side effect. RGB streaming is unavailable because of the verified copy overlap.",
                  style="Muted.TLabel", wraplength=420).pack(anchor="w")
        preview = ttk.LabelFrame(left, text="SCREEN-ONLY · 8 SLOTS", padding=10)
        preview.pack(fill="x", pady=(14, 0))
        self.light_canvas = tk.Canvas(preview, background=INSET, height=82, highlightthickness=0)
        self.light_canvas.pack(fill="x")
        self.animate_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(preview, text="Animate screen preview", variable=self.animate_var,
                        command=self._toggle_animation).pack(anchor="w", pady=(6, 0))
        ttk.Label(preview, text="Concept colors; this does not emulate native modes.", style="Muted.TLabel").pack(anchor="w")
        self.light_canvas.bind("<Configure>", lambda _e: self._draw_lighting())
        self._plan_panel(right, "lighting")
        self._watch("lighting", self.light_profile, self.light_mode, self.light_brightness,
                    self.light_speed, self.light_color)
        for var in (self.light_brightness, self.light_color):
            var.trace_add("write", lambda *_args: self._draw_lighting())

    def _lighting_values(self):
        return {"profile": int(self.light_profile.get()), "mode": int(self.light_mode.get()),
                "brightness": int(self.light_brightness.get()), "speed": int(self.light_speed.get()),
                "color": int(self.light_color.get())}

    def _draw_lighting(self):
        if self._closed:
            return
        canvas = self.light_canvas
        width = max(canvas.winfo_width(), 250)
        canvas.delete("all")
        brightness = 0.14 + int(self.light_brightness.get() or 0) * 0.18
        base = int(self.light_color.get() or 0) / 8
        for index in range(8):
            rgb = colorsys.hsv_to_rgb((base + index / 8 + self._phase) % 1, 0.66, brightness)
            color = "#" + "".join(f"{round(c * 255):02x}" for c in rgb)
            slot = width / 8
            canvas.create_rectangle(index * slot + 5, 12, (index + 1) * slot - 5, 53,
                                    fill=color, outline=LINE, width=1)
            canvas.create_text((index + .5) * slot, 68, text=str(index + 1), fill=MUTED, font=("Segoe UI", 9))

    def _toggle_animation(self):
        if self.animate_var.get() and not self._animation_scheduled:
            self._animation_tick()

    def _animation_tick(self):
        self._animation_scheduled = False
        if self._closed or not self.animate_var.get():
            return
        active = self.notebook.select() == str(self.tabs["Lighting"])
        if active:
            self._phase += 0.006 + int(self.light_speed.get() or 0) * 0.003
            self._draw_lighting()
        self._animation_scheduled = True
        self._schedule(90 if active else 500, self._animation_tick)

    def _power(self, parent):
        self._heading(parent, "Power & Fn behavior", "Firmware presets use uncalibrated durations. These settings are experimental and have no verified readback.")
        left, right = self._columns(parent)
        self.sleep_var = tk.StringVar(value="2")
        self.debounce_var = tk.StringVar(value="2")
        self.fn_var = tk.StringVar(value="Hold")
        ttk.Label(left, text="POWER PRESETS", foreground=MUTED, font=("Segoe UI Semibold", 9)).pack(anchor="w", pady=(0, 5))
        self._combo(left, "Sleep preset", self.sleep_var, ("Unchanged", "1", "2", "3", "4"))
        self._combo(left, "Debounce level", self.debounce_var, ("Unchanged", "1", "2", "3"))
        ttk.Label(left, text="Preset IDs are firmware choices with uncalibrated durations. ‘Unchanged’ omits that setting from the plan.",
                  style="Muted.TLabel", wraplength=420).pack(anchor="w", pady=(8, 0))
        self._action_controls(left, "power", self._power_values, "power")
        ttk.Separator(left).pack(fill="x", pady=14)
        ttk.Label(left, text="FN LATCH", foreground=MUTED, font=("Segoe UI Semibold", 9)).pack(anchor="w", pady=(0, 5))
        self._combo(left, "Fn mode", self.fn_var, ("Hold", "Latch"))
        ttk.Label(left, text="Choose momentary hold or latch. This uses the known configuration field; it does not add tap/hold behavior.",
                  style="Muted.TLabel", wraplength=420).pack(anchor="w", pady=(8, 0))
        self._action_controls(left, "fn_mode", self._fn_values, "power", prefix="Fn ")
        self._plan_panel(right, "power")
        self._watch("power", self.sleep_var, self.debounce_var, self.fn_var)

    def _power_values(self):
        return {key: int(variable.get()) for key, variable in
                (("sleep", self.sleep_var), ("debounce", self.debounce_var))
                if variable.get() != "Unchanged"}

    def _fn_values(self):
        return {"latch": self.fn_var.get() == "Latch"}

    def _firmware(self, parent):
        self._heading(parent, "Firmware Lab", "Inspectable ideas for a separate firmware project. No firmware is modified, flashed, or simulated as active here.")
        left, right = self._columns(parent, 2, 3)
        ttk.Label(left, text="REQUIRES FIRMWARE MODIFICATION", foreground=AMBER,
                  font=("Segoe UI Semibold", 10)).pack(anchor="w", pady=(2, 12))
        self.lab_tree = self._tree(left, [("feature", "Proposal", 220), ("state", "Status", 170)], height=7)
        self._lab_notes = {
            "knob": ("Knob routing", "The existing rotation and press handlers have been traced in the firmware. Custom behavior still needs a separate patch.\n\nPossible direction\nAssign rotation and press to distinct actions, with explicit layer behavior.\n\nRequired work\nImplement a localized event-mapping patch, package it, and validate behavior and recovery.\n\nThis app exposes no active custom knob control."),
            "tap": ("Tap / hold keys", "Tap/hold requires a firmware decision about timing, cancellation, held-key order, and layer transitions.\n\nPossible direction\nUse a tap action and a hold action on the same key, with a measured threshold.\n\nRequired work\nBuild and test the event state machine inside firmware. Normal remap and Fn-latch settings do not supply this feature.\n\nNo tap/hold settings are sent by this app."),
            "display": ("Display content", "The traced display interface sends a 24-bit number/status word. Its receiving controller is still unidentified; no bitmap, text, or GIF interface has been established.\n\nPossible direction\nAdapt the existing number/status output to show verified battery, layer, or macro state.\n\nRequired work\nMap the receiver's supported status fields, preserve the existing UI, and validate a separate firmware patch. Arbitrary graphics need further hardware/protocol evidence.\n\nThere is no verified normal configuration command for custom display content in this app."),
            "rgb": ("Onboard / wireless RGB", "Arbitrary RGB streaming is unavailable because the investigated copy path overlaps. Sending an RGB payload is not a supported workaround.\n\nPossible direction\nRepair and validate the firmware buffer path, or adapt the existing native effect engine for custom onboard effects.\n\nRequired work\nProve buffer bounds, transport framing, timing, and recovery before any live use.\n\nThe Lighting tab offers normal native settings and a screen-only eight-slot concept preview. It sends no F0 RGB stream."),
        }
        for key, (name, _note) in self._lab_notes.items():
            self.lab_tree.insert("", "end", iid=key, values=(name, "Firmware required"))
        self.lab_text = self._text(right, height=18)
        self.lab_tree.bind("<<TreeviewSelect>>", lambda _e: self._show_lab())
        self.lab_tree.selection_set("knob")
        self._show_lab()
        ttk.Label(left, text="These are proposals, not enabled capabilities.\nThere is deliberately no firmware Apply action.",
                  style="Muted.TLabel", wraplength=350).pack(anchor="w", pady=(12, 0))

    def _show_lab(self):
        selected = self.lab_tree.selection()
        if selected:
            title, body = self._lab_notes[selected[0]]
            self._set_text(self.lab_text, f"{title.upper()}\nREQUIRES FIRMWARE MODIFICATION\n\n{body}")

    def _profiles_tab(self, parent):
        self._heading(parent, "Your local profile collection", "Profiles are intended settings, not device readback. Save, import, export, and load never send anything to the keyboard.")
        left, right = self._columns(parent)
        self.profile_tree = self._tree(left, [("name", "Profile", 170), ("updated", "Updated", 170)], height=8)
        bar = ttk.Frame(left)
        bar.pack(fill="x", pady=(8, 5))
        ttk.Button(bar, text="Load selected", command=self._load_profile).pack(side="left")
        ttk.Button(bar, text="Export JSON", command=self._export_profile).pack(side="left", padx=6)
        ttk.Button(bar, text="Import JSON", command=self._import_profile).pack(side="left")
        ttk.Button(left, text="Refresh collection", command=self._refresh_profiles).pack(anchor="w", pady=(4, 10))
        ttk.Label(left, text="Loading copies a profile into the editors and staged plan. Each device change still needs its own preview and Apply.",
                  style="Muted.TLabel", wraplength=420).pack(anchor="w")
        self.profile_tree.bind("<<TreeviewSelect>>", lambda _e: self._select_profile())
        ttk.Label(right, text="CURRENT STAGED PLAN", foreground=ACCENT,
                  font=("Segoe UI Semibold", 10)).pack(anchor="w", pady=(0, 8))
        self.profile_name = tk.StringVar(value="My keyboard profile")
        ttk.Entry(right, textvariable=self.profile_name).pack(fill="x", pady=(0, 8))
        bar = ttk.Frame(right)
        bar.pack(fill="x", pady=(0, 10))
        ttk.Button(bar, text="Save staged plan", style="Accent.TButton", command=self._save_profile).pack(side="left")
        ttk.Button(bar, text="Clear staged plan", command=self._clear_draft).pack(side="left", padx=7)
        self.profile_text = self._text(right, height=12)
        self._set_text(self.profile_text, "{}\n\nUse ‘Stage in local profile’ on the settings tabs to build a plan.")

    def _activity(self, parent):
        self._heading(parent, "Activity", "Local receipts, validation results, and device operations. A sent report is not an acknowledgement from the keyboard.")
        ttk.Button(parent, text="Refresh activity", command=self._refresh_activity).pack(anchor="e", pady=(0, 8))
        self.activity_tree = self._tree(parent, [("time", "Time", 200), ("level", "Level", 90),
                                                ("message", "Message", 600)], height=9)
        self.activity_tree.bind("<<TreeviewSelect>>", lambda _e: self._show_activity())
        ttk.Label(parent, text="SELECTED RECEIPT", foreground=MUTED,
                  font=("Segoe UI Semibold", 9)).pack(anchor="w", pady=(12, 6))
        self.activity_text = self._text(parent, height=5)
        self._set_text(self.activity_text, "Select an activity row to inspect its details.")

    def _schedule(self, delay, callback):
        if self._closed:
            return
        token = None
        def run():
            self._after_ids.discard(token)
            if not self._closed:
                callback()
        token = self.root.after(delay, run)
        self._after_ids.add(token)

    def _worker(self):
        while not self._stop.is_set():
            try:
                key, operation = self._work.get(timeout=0.1)
            except queue.Empty:
                continue
            if self._stop.is_set():
                break
            try:
                result = operation()
                self._results.put((key, result, None))
            except Exception as exc:
                self._results.put((key, None, exc))

    def _submit(self, key, label, operation, callback=None, button=None):
        if self._closed:
            return False
        if key in self._pending:
            self._notice(f"{label} is already queued or running.")
            return False
        self._pending[key] = (label, callback, button)
        if button is not None:
            button.configure(state="disabled")
        self._notice(f"{label}…")
        self._work.put((key, operation))
        return True

    def _drain_results(self):
        while not self._closed:
            try:
                key, result, error = self._results.get_nowait()
            except queue.Empty:
                break
            pending = self._pending.pop(key, None)
            if pending is None:
                continue
            label, callback, button = pending
            if button is not None:
                button.configure(state="normal")
            if error is not None:
                self._error(f"{label}: {error}")
                if key.startswith("apply:"):
                    self._invalidate(key.split(":", 1)[1])
            else:
                try:
                    if callback:
                        callback(result)
                    else:
                        self._notice(f"{label} completed.")
                except Exception as exc:
                    self._error(f"Could not display {label.lower()}: {exc}")
        self._schedule(60, self._drain_results)

    def _notice(self, message, color=MUTED):
        if self._closed:
            return
        self.status_var.set(message)
        self.status_label.configure(foreground=color)

    def _error(self, message):
        self._notice(message, RED)
        self._local_activity.append({"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
                                     "level": "error", "message": message})
        if hasattr(self, "activity_tree"):
            self._render_activity(getattr(self, "_service_activity", []))

    def _discover(self):
        def done(devices):
            self._devices = {}
            for dev in devices:
                label = f"{dev.get('name', 'GK10')} · {dev.get('transport', 'usb').upper()} · {dev.get('serial') or dev['id']}"
                if label in self._devices:
                    label += f" · {len(self._devices) + 1}"
                self._devices[label] = dev
            self.device_combo.configure(values=("No device selected",) + tuple(self._devices))
            self.device_var.set("No device selected")
            self._invalidate_all()
            self._notice(f"Found {len(devices)} eligible device(s). Select a target explicitly.")
        self._submit("discover", "Discovering eligible devices", self.service.discover, done, self.discover_button)

    def _selected_device(self):
        device = self._devices.get(self.device_var.get())
        if not device:
            raise ValueError("Discover and explicitly select a USB/receiver device first.")
        return device["id"]

    def _refresh_history(self):
        self._submit("history", "Loading local history", lambda: self.service.history(limit=120), self._render_history)

    def _render_history(self, observations):
        self._observations = list(observations or [])
        self.history_tree.delete(*self.history_tree.get_children())
        ordered = sorted(self._observations, key=lambda r: str(r.get("timestamp", "")))
        for record in reversed(ordered):
            def val(key):
                return "—" if record.get(key) is None else record[key]
            self.history_tree.insert("", "end", values=(_stamp(record.get("timestamp")),
                         str(record.get("source", "unknown")).upper(), val("reported_percent"),
                         val("target_percent"), val("sensor_sample")))
        if ordered:
            latest = ordered[-1]
            for key, var in self.metrics.items():
                value = latest.get(key)
                var.set(str(value).upper() if key == "source" else "—" if value is None else
                        f"{value}%" if "percent" in key else str(value))
            self.observation_var.set(f"Latest {str(latest.get('source', 'unknown')).upper()} observation · {_stamp(latest.get('timestamp'))}")
            warnings = latest.get("warnings") or []
            self.dashboard_warning.set(" · ".join(map(str, warnings)) if warnings else
                "A sensor sample is not pack voltage. Fragmented snapshots are not coherent averages.")
        else:
            self.observation_var.set("No observations yet. Request a read when the connection is ready.")
        self._draw_chart()
        self._notice(f"Loaded {len(ordered)} local observations. No live read requested.")

    def _read_bt(self):
        confirmed, unplugged = bool(self.bt_var.get()), bool(self.unplugged_var.get())
        if not confirmed or not unplugged:
            self._error("Confirm Bluetooth mode and USB unplugged before requesting a Bluetooth read.")
            return
        def done(record):
            records = self._observations + [record]
            self._render_history(records[-120:])
            self._refresh_activity()
            if record.get("ok") is False:
                self._notice(str(record.get("message", "Bluetooth measurement did not complete. Inspect the saved warnings.")), AMBER)
            else:
                self._notice(f"{str(record.get('source', 'live')).upper()} Bluetooth observation received. Sensor values remain raw units.", ACCENT)
        self._submit("bluetooth", "Reading Bluetooth once", lambda: self.service.read_bluetooth(
            confirm_bt=confirmed, confirm_unplugged=unplugged), done, self.bt_button)

    def _read_usb(self):
        try:
            device_id = self._selected_device()
        except ValueError as exc:
            self._error(str(exc))
            return
        def done(result):
            self._local_activity.append({"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "level": "info", "message": "USB status response", "details": result})
            self._refresh_activity()
            source = str(result.get("source", "demo" if self.demo else "live")).upper()
            self._notice(f"{source} USB status receipt available in Activity. Charging state is unknown.", ACCENT)
        self._submit("usb", "Reading USB status", lambda: self.service.read_usb(device_id), done, self.usb_button)

    def _draw_chart(self):
        canvas = self.chart
        canvas.delete("all")
        width, height = max(canvas.winfo_width(), 500), max(canvas.winfo_height(), 160)
        records = sorted(self._observations, key=lambda r: str(r.get("timestamp", "")))[-60:]
        if not records:
            canvas.create_text(width / 2, height / 2, text="Local history will appear here", fill=MUTED,
                               font=("Segoe UI", 12))
            return
        # Never connect demo points to live/saved observations.
        source = str(records[-1].get("source", "unknown"))
        records = [r for r in records if (r.get("source") == "demo") == (source == "demo")]
        mid = width * 0.53
        areas = [(45, mid - 25, "Sensor · raw units", [("sensor_sample", ACCENT)]),
                 (mid + 40, width - 25, "Percent · target / reported", [("target_percent", AMBER), ("reported_percent", BLUE)])]
        for x0, x1, label, fields in areas:
            top, bottom = 38, height - 27
            values = [float(r[key]) for r in records for key, _color in fields if isinstance(r.get(key), (int, float))]
            ymin = min(values) if values else 0
            ymax = max(values) if values else 1
            if len(fields) > 1:
                ymin, ymax = 0, 100
            if ymin == ymax:
                ymin, ymax = ymin - 1, ymax + 1
            canvas.create_text(x0, 17, anchor="w", text=label, fill=MUTED, font=("Segoe UI Semibold", 9))
            for fraction in (0, .5, 1):
                y = bottom - fraction * (bottom - top)
                canvas.create_line(x0, y, x1, y, fill=LINE)
                canvas.create_text(x0 - 7, y, text=f"{ymin + fraction * (ymax - ymin):g}",
                                   anchor="e", fill=MUTED, font=("Segoe UI", 8))
            for key, color in fields:
                segment = []
                for index, record in enumerate(records):
                    value = record.get(key)
                    if not isinstance(value, (int, float)):
                        if len(segment) >= 4:
                            canvas.create_line(*segment, fill=color, width=2)
                        segment = []
                        continue
                    x = x0 + index / max(1, len(records) - 1) * (x1 - x0)
                    y = bottom - (float(value) - ymin) / (ymax - ymin) * (bottom - top)
                    segment.extend((x, y))
                    canvas.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline="")
                if len(segment) >= 4:
                    canvas.create_line(*segment, fill=color, width=2)
        provenance = "DEMO ONLY" if source == "demo" else "SAVED + LIVE · see rows for provenance"
        canvas.create_text(width - 25, height - 10, anchor="e", text=f"{provenance} · ordered samples, not elapsed time", fill=MUTED, font=("Segoe UI", 8))

    def _invalidate(self, key):
        self._plans.pop(key, None)
        widgets = self._plan_widgets.get(key)
        if widgets:
            widgets[0].set("Settings changed · preview again before sending")

    def _invalidate_all(self):
        for key in tuple(self._plan_widgets):
            self._invalidate(key)

    def _preview(self, action, getter, key):
        try:
            values = copy.deepcopy(getter())
        except (ValueError, TypeError) as exc:
            self._error(str(exc))
            return
        self._plans.pop(key, None)
        def done(plan):
            try:
                current = _json(getter())
            except (ValueError, TypeError):
                current = None
            if current != _json(values):
                self._notice("Preview finished for earlier settings; preview the current values again.", AMBER)
                return
            self._show_plan(key, action, values, plan)
            self._notice("Preview ready. Review warnings and reports before Apply.", ACCENT)
        self._submit(f"preview:{key}", "Compiling report preview", lambda: self.service.preview(action, values), done)

    def _show_plan(self, key, action, values, plan):
        self._plans[key] = (action, _json(values), copy.deepcopy(plan))
        title, widget = self._plan_widgets[key]
        experimental = bool(plan.get("experimental"))
        title.set(("EXPERIMENTAL · " if experimental else "ESTABLISHED · ") + str(plan.get("summary", action)))
        lines = [str(plan.get("summary", action)), "", "VALUES", json.dumps(values, indent=2, ensure_ascii=False)]
        if plan.get("warnings"):
            lines.extend(["", "WARNINGS", *["• " + str(w) for w in plan["warnings"]]])
        reports, delays = plan.get("reports", []), plan.get("delays_ms", [])
        lines.extend(["", f"EXACT REPORTS · {len(reports)}", "65 bytes each; includes report ID."])
        for index, report in enumerate(reports):
            report_hex = report.hex() if isinstance(report, bytes) else str(report)
            compact = report_hex.replace(" ", "")
            spaced = " ".join(compact[i:i + 2] for i in range(0, len(compact), 2))
            delay = delays[index] if index < len(delays) else 0
            lines.extend(["", f"Report {index + 1} · pause after: {delay} ms", spaced])
        lines.extend(["", "Sending is unacknowledged. This preview does not read current device settings."])
        self._set_text(widget, "\n".join(lines))

    def _apply(self, action, getter, key):
        try:
            values = copy.deepcopy(getter())
            device_id = self._selected_device()
            plan = self._plans.get(key)
            if not plan or plan[0] != action or plan[1] != _json(values):
                self._preview(action, getter, key)
                self._notice("A fresh preview is required. Review it, then click Apply again.", AMBER)
                return
            allow_experimental = bool(self.experimental_var.get())
            if plan[2].get("experimental") and not allow_experimental:
                raise ValueError("This action is experimental. Enable ‘Allow experimental writes’ for this session before Apply.")
        except (ValueError, TypeError) as exc:
            self._error(str(exc))
            return
        # Capture values, identity, and opt-in now; the worker never reads Tk variables.
        def done(result):
            self._plans.pop(key, None)
            status = str(result.get("status", "unknown"))
            count = result.get("report_count", result.get("completed_reports", "unknown"))
            detail = str(result.get("message", ""))
            if status == "sent_unacknowledged":
                message = f"SENT · UNVERIFIED — {count} report(s). {detail}"
            elif status == "demo_only":
                message = f"DEMO ONLY · {count} report(s) simulated. {detail}"
            else:
                message = f"{status.upper()} · {count} completed report(s). {detail}"
            self._plan_widgets[key][0].set(message)
            self._notice(message, AMBER)
            self._local_activity.append({"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
                 "level": "warning", "message": message, "details": result})
            self._refresh_activity()
        self._submit(f"apply:{key}", f"Sending {action} reports once", lambda: self.service.apply(
            action, values, device_id, allow_experimental=allow_experimental), done)

    def _stage(self, action, getter, key):
        try:
            values = copy.deepcopy(getter())
        except (ValueError, TypeError) as exc:
            self._error(str(exc))
            return
        def done(plan):
            if action in ("remap", "restore_remap"):
                mapping = dict(values)
                if action == "restore_remap":
                    mapping["destination"] = mapping["source"]
                self._draft.setdefault("mappings", [])[:] = [m for m in self._draft.get("mappings", [])
                    if (m["bank"], m["source"]) != (mapping["bank"], mapping["source"])] + [mapping]
            elif action == "macro":
                self._draft.setdefault("macros", [])[:] = [m for m in self._draft.get("macros", [])
                    if (m["bank"], m["trigger"]) != (values["bank"], values["trigger"])] + [values]
            else:
                self._draft[action] = values
            self._render_draft()
            self._show_plan(key, action, values, plan)
            self._notice(f"Staged {action} locally. No device command sent.", ACCENT)
        self._submit(f"stage:{key}", "Validating staged settings", lambda: self.service.preview(action, values), done)

    def _render_draft(self):
        self.draft_var.set(f"{len(self._draft)} staged section(s)")
        self._set_text(self.profile_text, json.dumps(self._draft, indent=2, ensure_ascii=False))
        self.mapping_tree.delete(*self.mapping_tree.get_children())
        for index, mapping in enumerate(self._draft.get("mappings", [])):
            self.mapping_tree.insert("", "end", iid=str(index), values=(mapping["bank"],
                self._key_labels.get(mapping["source"], str(mapping["source"])),
                self._key_labels.get(mapping["destination"], str(mapping["destination"]))))

    def _remove_mapping(self):
        selected = self.mapping_tree.selection()
        if selected:
            self._draft["mappings"].pop(int(selected[0]))
            if not self._draft["mappings"]:
                del self._draft["mappings"]
            self._render_draft()

    def _edit_mapping(self):
        selected = self.mapping_tree.selection()
        if selected:
            mapping = self._draft["mappings"][int(selected[0])]
            self.key_bank.set(str(mapping["bank"]))
            self.key_source.set(self._key_labels[mapping["source"]])
            self.key_destination.set(self._key_labels[mapping["destination"]])

    def _refresh_profiles(self):
        def done(profiles):
            self._profiles = {p["id"]: p for p in profiles}
            self.profile_tree.delete(*self.profile_tree.get_children())
            for profile in profiles:
                self.profile_tree.insert("", "end", iid=profile["id"], values=(profile["name"], _stamp(profile.get("updated_at"))))
            self._notice(f"{len(profiles)} local profile(s) available.")
        self._submit("profiles", "Loading profile collection", self.service.list_profiles, done)

    def _select_profile(self):
        selected = self.profile_tree.selection()
        if selected and selected[0] in self._profiles:
            self._notice(f"Selected ‘{self._profiles[selected[0]]['name']}’. Load copies its plan into the editors; it sends nothing.")

    def _profile_id(self):
        selected = self.profile_tree.selection()
        if not selected:
            raise ValueError("Select a saved profile first.")
        return selected[0]

    def _save_profile(self):
        name = self.profile_name.get().strip()
        if not name:
            self._error("Give the staged profile a name before saving.")
            return
        data = copy.deepcopy(self._draft)
        def done(profile):
            self._refresh_profiles()
            self._notice(f"Saved ‘{profile['name']}’ locally. No device command sent.", ACCENT)
        self._submit("profile-save", "Saving local profile", lambda: self.service.save_profile(name, data), done)

    def _load_profile(self):
        try:
            profile_id = self._profile_id()
        except ValueError as exc:
            self._error(str(exc))
            return
        self._submit("profile-load", "Loading profile into editors", lambda: self.service.load_profile(profile_id), self._populate_profile)

    def _populate_profile(self, profile):
        self._draft = copy.deepcopy(profile["data"])
        self.profile_name.set(profile["name"])
        mappings = self._draft.get("mappings", [])
        if mappings:
            mapping = mappings[0]
            self.key_bank.set(str(mapping["bank"]))
            self.key_source.set(self._key_labels[mapping["source"]])
            self.key_destination.set(self._key_labels[mapping["destination"]])
        macros = self._draft.get("macros", [])
        if macros:
            macro = macros[0]
            self.macro_bank.set(str(macro["bank"]))
            self.macro_trigger.set(self._key_labels[macro["trigger"]])
            self.macro_repeats.set(str(macro["repeats"]))
            self._events = copy.deepcopy(macro["events"])
            self._render_events()
        if "lighting" in self._draft:
            values = self._draft["lighting"]
            for key, var in [("profile", self.light_profile), ("mode", self.light_mode),
                             ("brightness", self.light_brightness), ("speed", self.light_speed), ("color", self.light_color)]:
                var.set(str(values[key]))
        if "power" in self._draft:
            values = self._draft["power"]
            self.sleep_var.set(str(values.get("sleep", "Unchanged")))
            self.debounce_var.set(str(values.get("debounce", "Unchanged")))
        if "fn_mode" in self._draft:
            self.fn_var.set("Latch" if self._draft["fn_mode"]["latch"] else "Hold")
        self._invalidate_all()
        self._render_draft()
        self._notice(f"Loaded ‘{profile['name']}’ as a local staged plan. Nothing sent to the keyboard.", ACCENT)

    def _clear_draft(self):
        self._draft = {}
        self._render_draft()
        self._notice("Cleared the local staged plan. Editor values and device state are unchanged.")

    def _export_profile(self):
        try:
            profile_id = self._profile_id()
        except ValueError as exc:
            self._error(str(exc))
            return
        path = filedialog.asksaveasfilename(parent=self.root, title="Export local profile",
                      defaultextension=".json", filetypes=[("JSON profile", "*.json")], initialfile="keyboard-profile.json")
        if path:
            self._submit("profile-export", "Exporting local profile", lambda: self.service.export_profile(profile_id, path),
                         lambda _r: self._notice(f"Exported local profile to {path}", ACCENT))

    def _import_profile(self):
        path = filedialog.askopenfilename(parent=self.root, title="Import local profile",
                                         filetypes=[("JSON profile", "*.json")])
        if path:
            def done(profile):
                self._refresh_profiles()
                self._notice(f"Imported ‘{profile['name']}’ into the local collection. Load it separately to edit.", ACCENT)
            self._submit("profile-import", "Validating and importing profile", lambda: self.service.import_profile(path), done)

    def _refresh_activity(self):
        self._submit("activity", "Loading operation receipts", lambda: self.service.activity(limit=200), self._render_activity)

    def _render_activity(self, entries):
        self._service_activity = list(entries or [])
        records = self._service_activity + self._local_activity
        records.sort(key=lambda item: str(item.get("timestamp", item.get("time", ""))), reverse=True)
        self.activity_tree.delete(*self.activity_tree.get_children())
        self._activity_rows = {}
        for index, record in enumerate(records[:200]):
            key = str(index)
            self._activity_rows[key] = record
            self.activity_tree.insert("", "end", iid=key, values=(_stamp(record.get("timestamp", record.get("time"))),
                 str(record.get("level", "info")).upper(), record.get("message", str(record))))

    def _show_activity(self):
        selected = self.activity_tree.selection()
        if selected:
            self._set_text(self.activity_text, json.dumps(self._activity_rows[selected[0]], indent=2, ensure_ascii=False, default=str))

    def shutdown(self):
        """Cancel callbacks and queued operations; an in-flight service call can finish."""
        self._closed = True
        self._stop.set()
        for token in tuple(self._after_ids):
            try:
                self.root.after_cancel(token)
            except tk.TclError:
                pass
        self._after_ids.clear()
        while True:
            try:
                self._work.get_nowait()
            except queue.Empty:
                break
        self._pending.clear()

    def _close(self):
        if getattr(self, "_closing", False):
            return
        self._closing = True
        self._notice("Closing after the current operation finishes; queued operations are cancelled.", AMBER)
        self.shutdown()
        # A daemon worker alone would let process exit interrupt a multi-report
        # macro. Keep Tk alive until its current serialized operation returns.
        def finish():
            if self.worker.is_alive():
                self._after_ids.add(self.root.after(75, finish))
            else:
                for token in tuple(self._after_ids):
                    try:
                        self.root.after_cancel(token)
                    except tk.TclError:
                        pass
                self._after_ids.clear()
                self.root.destroy()
        finish()
