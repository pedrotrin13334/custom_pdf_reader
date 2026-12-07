"""Tkinter desktop application: PDF viewer + synchronized narration."""

from __future__ import annotations

import queue
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .models import Cue, Highlight, Script
from .pdf_view import PdfDocumentError, PdfViewer
from .player import AudioUnavailable, NarrationPlayer
from .script_parser import ScriptError, parse_script
from .speech import (
    DEFAULT_EDGE_VOICE,
    PreparationCancelled,
    PreparedSpeech,
    SpeechError,
    SpeechPreparer,
)

APP_NAME = "PDF Narrator"
WARM_BG = "#f2eee6"
INK = "#20252b"
MUTED = "#666b70"
ACCENT = "#a84f23"
TREE_BG = "#fbfaf6"


SCRIPT_HELP = """\
TIMESTAMPED NARRATION SCRIPT
===========================

Each cue starts with a timestamp.  Everything after the directives is spoken.
Lines without a timestamp continue the previous cue.  A blank line creates a
short paragraph pause.

    # comments start with #
    [00:00] [page 1] [tag: "Introduction"] [text: "Exact words"] Welcome to the tour.
    [00:08] [page 1] This sentence has no highlight target.
    [00:14] [page 2] [tag: "Charts"] [rect: 0.08 0.40 0.92 0.75] This chart is worth a look.
    [00:21] [page 3] [image: 0.10 0.25 0.90 0.65] A highlighted picture region.

Timestamps may be [MM:SS] or [HH:MM:SS], and may have milliseconds.
Page numbers are inherited when omitted on the next cue.

DIRECTIVES (put these before the narration)
    [page 2]        go to page 2 (required on the first cue)
    [p2]            shorthand for [page 2]
    [text: "..."]   highlight searchable words on that page
    [rect: x0 y0 x1 y1]
                    highlight a rectangle using page fractions (0 to 1,
                    measured from the top-left of the displayed page)
    [image: ...]    same as rect (useful for charts and pictures)
    [box: x0 y0 x1 y1]
                    highlight a rectangle using PDF points
    [whole page]    outline the whole page
    [none]          clear the highlight for this cue
    [pause: 0.8]    wait an extra 0.8 s after the cue
    [tag: "Name"]   mark this cue as a Go / Go back destination

TAGGED SKIPPING
    Go and Go back (Ctrl+Right / Ctrl+Left) jump to the next or previous
    tagged cue.  If a script has no tags yet, they step through all cues.
    While playing, they continue from the new cue; when paused, they stay
    paused at the new cue.  They start playback when used from idle.

EXPRESSIVE PAUSES
Inline pauses split the speech at that point:

    The inner planets are rocky. {pause: 0.5} The outer planets are gas giants.

The checkbox "Respect timestamps" controls whether recorded timestamps act as
minimum start times (on) or cues play back-to-back (off).  In both modes speech
never overlaps; a long line simply starts the next cue as soon as it ends.

WINDOW
    F11         Enter / leave full screen.  In full screen the top controls
                are hidden; move the pointer to the top edge to reveal them.
    Escape      Exit full screen, or stop playback when not in full screen
    Ctrl+B      Show / hide the narration panel on the right

KEYBOARD SHORTCUTS
    Space       Play / pause
    Ctrl+Left   Go back to the previous tagged cue
    Ctrl+Right  Go to the next tagged cue
    Left/Right  Previous / next page
    Ctrl+O      Open PDF
    Ctrl+Shift+O  Open narration script
    Ctrl+F      Fit page width
    Ctrl++      Zoom in
    Ctrl+-      Zoom out
"""


class NarratorApp(tk.Tk):
    def __init__(
        self,
        *,
        pdf_path: str | None = None,
        script_path: str | None = None,
        engine: str = "auto",
        edge_voice: str = DEFAULT_EDGE_VOICE,
        system_voice: str | None = None,
        rate: int = 0,
        cache_dir: str | None = None,
        respect_timestamps: bool = True,
    ):
        super().__init__()
        self.pdf_path: Path | None = None
        self.script_path: Path | None = None
        self.script: Script | None = None
        self._initial_pdf = pdf_path
        self._initial_script = script_path

        self._preparer = SpeechPreparer(
            engine=engine,
            edge_voice=edge_voice,
            system_voice=system_voice,
            rate=rate,
            cache_dir=cache_dir,
        )
        self._assets: list[list[str]] | None = None
        self._preparing = False
        self._prepare_token = 0
        self._prepare_cancel: threading.Event | None = None
        self._prepare_manual = False
        self._autoplay_after_prepare: int | None = None
        self._player_state = "idle"
        self._selected_cue_index = 0
        self._current_cue_index = -1
        self._player: NarrationPlayer | None = None
        self._player_error: str | None = None
        self._closing = False
        self._ui_queue: queue.Queue = queue.Queue()
        self._poll_job = None
        self._updating_tree = False
        self._status_base = ""
        self._highlight_warning: str | None = None
        self._invalid_cues: set[int] = set()
        self._fullscreen = False
        self._restore_geometry: str | None = None
        self._geometry_restore_job = None
        self._top_chrome_visible = True
        self._chrome_hide_job = None
        self._chrome_height = 90
        self._sidebar_visible = True
        self._menubar: tk.Menu | None = None

        self._page_var = tk.StringVar(value="Page – / –")
        self._zoom_var = tk.StringVar(value="Fit width")
        self._status_var = tk.StringVar(value="Open a PDF and a timestamped script to begin.")
        self._voice_var = tk.StringVar(value="")
        self._play_text = tk.StringVar(value="Play")
        self._detail_heading = tk.StringVar(value="No cue selected")
        self._detail_target = tk.StringVar(value="")
        self._timestamps_var = tk.BooleanVar(value=respect_timestamps)
        self._script_count_var = tk.StringVar(value="")
        self._panel_text = tk.StringVar(value="Hide panel")
        self._fullscreen_text = tk.StringVar(value="Full screen")
        self._tag_hint_var = tk.StringVar(
            value="Tip: use [tag: Name] for Go / Go back."
        )
        self._empty_state: tk.Frame | None = None

        self._configure_window()
        self._configure_styles()
        self._build_menu()
        self._build_ui()
        self._bind_keys()
        self._init_player()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._poll_job = self.after(60, self._poll_ui_queue)
        self.after(120, self._load_initial_files)

    # ------------------------------------------------------------------ setup
    def _configure_window(self) -> None:
        self.title(APP_NAME)
        self.geometry("1320x860")
        self.minsize(1000, 650)
        self.configure(background=WARM_BG)

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        default_font = ("DejaVu Sans", 10)
        style.configure(".", font=default_font, background=WARM_BG, foreground=INK)
        style.configure("TFrame", background=WARM_BG)
        style.configure("Toolbar.TFrame", background="#e8e2d6")
        style.configure("Status.TFrame", background="#e8e2d6")
        style.configure("TLabel", background=WARM_BG, foreground=INK)
        style.configure("Toolbar.TLabel", background="#e8e2d6", foreground=INK)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("ToolbarMuted.TLabel", background="#e8e2d6", foreground=MUTED)
        style.configure("TButton", padding=(10, 5), background="#fbfaf6", foreground=INK)
        style.map(
            "TButton",
            background=[("active", "#ffffff"), ("disabled", "#e1ddd4")],
            foreground=[("disabled", "#9a978f")],
        )
        style.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground="#ffffff",
            padding=(14, 5),
        )
        style.map(
            "Accent.TButton",
            background=[("active", "#c15c2b"), ("disabled", "#c9b3a4")],
            foreground=[("disabled", "#f4ece4")],
        )
        style.configure("TSeparator", background="#c9c3b7")
        style.configure("TCheckbutton", background="#e8e2d6", foreground=INK)
        style.map("TCheckbutton", background=[("active", "#e8e2d6")])
        style.configure(
            "Treeview",
            background=TREE_BG,
            fieldbackground=TREE_BG,
            foreground=INK,
            rowheight=28,
            borderwidth=0,
        )
        style.configure(
            "Treeview.Heading",
            background="#e8e2d6",
            foreground="#4b4f54",
            font=("DejaVu Sans", 9, "bold"),
            padding=(5, 5),
            relief="flat",
        )
        style.map("Treeview.Heading", background=[("active", "#ddd6c9")])
        style.map(
            "Treeview",
            background=[("selected", "#3f6668")],
            foreground=[("selected", "#ffffff")],
        )
        style.configure(
            "Horizontal.TProgressbar",
            background=ACCENT,
            troughcolor="#d7d1c5",
            borderwidth=0,
            thickness=8,
        )

    def _build_menu(self) -> None:
        menubar = tk.Menu(self)
        self._menubar = menubar
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(
            label="Open PDF…", accelerator="Ctrl+O", command=self._open_pdf_dialog
        )
        file_menu.add_command(
            label="Open Narration Script…",
            accelerator="Ctrl+Shift+O",
            command=self._open_script_dialog,
        )
        file_menu.add_command(label="Reload Script", command=self._reload_script)
        file_menu.add_separator()
        file_menu.add_command(label="Quit", accelerator="Ctrl+Q", command=self._on_close)
        menubar.add_cascade(label="File", menu=file_menu)

        playback_menu = tk.Menu(menubar, tearoff=False)
        playback_menu.add_command(
            label="Play / Pause", accelerator="Space", command=self._toggle_play
        )
        playback_menu.add_command(label="Pause", command=self._pause_playback)
        playback_menu.add_command(
            label="Stop", accelerator="Esc", command=self._stop_playback
        )
        playback_menu.add_separator()
        playback_menu.add_command(
            label="Go back",
            accelerator="Ctrl+Left",
            command=lambda: self._skip(-1),
        )
        playback_menu.add_command(
            label="Go",
            accelerator="Ctrl+Right",
            command=lambda: self._skip(1),
        )
        playback_menu.add_separator()
        playback_menu.add_checkbutton(
            label="Respect timestamps",
            variable=self._timestamps_var,
            command=self._timestamps_changed,
        )
        menubar.add_cascade(label="Playback", menu=playback_menu)

        view_menu = tk.Menu(menubar, tearoff=False)
        view_menu.add_command(label="Fit page width", accelerator="Ctrl+F", command=self._fit_width)
        view_menu.add_command(
            label="Zoom in", accelerator="Ctrl++", command=lambda: self._zoom(1)
        )
        view_menu.add_command(
            label="Zoom out", accelerator="Ctrl+-", command=lambda: self._zoom(-1)
        )
        view_menu.add_separator()
        view_menu.add_command(label="Previous page", command=self._previous_page)
        view_menu.add_command(label="Next page", command=self._next_page)
        view_menu.add_separator()
        view_menu.add_command(
            label="Show/hide narration panel",
            accelerator="Ctrl+B",
            command=self._toggle_sidebar,
        )
        view_menu.add_command(
            label="Full screen",
            accelerator="F11",
            command=self._toggle_fullscreen,
        )
        menubar.add_cascade(label="View", menu=view_menu)

        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="Script format & shortcuts", command=self._show_help)
        help_menu.add_command(label="About", command=self._show_about)
        menubar.add_cascade(label="Help", menu=help_menu)
        self.configure(menu=menubar)

    def _build_ui(self) -> None:
        self.rowconfigure(3, weight=1)
        self.columnconfigure(0, weight=1)

        self._toolbar = ttk.Frame(self, style="Toolbar.TFrame", padding=(10, 7))
        self._toolbar.grid(row=0, column=0, sticky="ew")
        toolbar = self._toolbar

        self._transport = ttk.Frame(
            self, style="Toolbar.TFrame", padding=(10, 0, 10, 8)
        )
        self._transport.grid(row=1, column=0, sticky="ew")
        transport = self._transport
        self._top_sep = ttk.Separator(self, orient="horizontal")
        self._top_sep.grid(row=2, column=0, sticky="ew")

        def tb_button(parent, text, command, **kwargs):
            return ttk.Button(parent, text=text, command=command, **kwargs)

        tb_button(toolbar, "Open PDF…", self._open_pdf_dialog, width=9).pack(side="left", padx=(0, 4))
        tb_button(toolbar, "Script…", self._open_script_dialog, width=8).pack(
            side="left", padx=(0, 10)
        )
        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=4)
        self._prev_btn = tb_button(toolbar, "‹", self._previous_page, width=1)
        self._prev_btn.pack(side="left", padx=(5, 1))
        ttk.Label(toolbar, textvariable=self._page_var, style="Toolbar.TLabel").pack(
            side="left", padx=7
        )
        self._next_btn = tb_button(toolbar, "›", self._next_page, width=1)
        self._next_btn.pack(side="left", padx=(1, 8))
        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=4)
        self._fit_btn = tb_button(toolbar, "Fit", self._fit_width, width=3)
        self._fit_btn.pack(side="left", padx=(4, 3))
        self._zoom_out_btn = tb_button(toolbar, "−", lambda: self._zoom(-1), width=1)
        self._zoom_out_btn.pack(side="left")
        ttk.Label(
            toolbar,
            textvariable=self._zoom_var,
            style="ToolbarMuted.TLabel",
            width=7,
            anchor="center",
        ).pack(side="left", padx=2)
        self._zoom_in_btn = tb_button(toolbar, "+", lambda: self._zoom(1), width=1)
        self._zoom_in_btn.pack(side="left", padx=(0, 8))

        self._timestamps_check = ttk.Checkbutton(
            toolbar,
            text="Respect timestamps",
            variable=self._timestamps_var,
            command=self._timestamps_changed,
        )
        self._timestamps_check.pack(side="right", padx=(8, 2))
        self._panel_btn = ttk.Button(
            toolbar,
            textvariable=self._panel_text,
            command=self._toggle_sidebar,
            width=10,
        )
        self._panel_btn.pack(side="right", padx=(8, 0))

        self._back_btn = tb_button(
            transport, "Go back", lambda: self._skip(-1), width=8
        )
        self._back_btn.pack(side="left", padx=(0, 4))
        self._play_btn = ttk.Button(
            transport,
            textvariable=self._play_text,
            command=self._play_or_resume,
            style="Accent.TButton",
            width=7,
        )
        self._play_btn.pack(side="left", padx=(0, 4))
        self._pause_btn = tb_button(
            transport, "Pause", self._pause_playback, width=6
        )
        self._pause_btn.pack(side="left", padx=(0, 4))
        self._go_btn = tb_button(transport, "Go", lambda: self._skip(1), width=4)
        self._go_btn.pack(side="left", padx=(0, 8))
        self._stop_btn = tb_button(transport, "Stop", self._stop_playback, width=4)
        self._stop_btn.pack(side="left", padx=(0, 8))
        self._fullscreen_btn = ttk.Button(
            transport,
            textvariable=self._fullscreen_text,
            command=self._toggle_fullscreen,
            width=15,
        )
        self._fullscreen_btn.pack(side="right", padx=(8, 0))
        ttk.Separator(transport, orient="vertical").pack(side="left", fill="y", padx=4)
        ttk.Label(
            transport,
            textvariable=self._tag_hint_var,
            style="ToolbarMuted.TLabel",
            anchor="w",
        ).pack(side="left", fill="x", expand=True, padx=(6, 0))

        main = ttk.Frame(self)
        main.grid(row=3, column=0, sticky="nsew")
        main.rowconfigure(0, weight=1)
        main.columnconfigure(0, weight=1)

        self._viewer = PdfViewer(
            main,
            on_page_changed=self._on_page_changed,
            on_highlight_message=self._on_highlight_message,
            on_view_changed=self._on_view_changed,
        )
        self._viewer.grid(row=0, column=0, sticky="nsew")
        self._pdf_host = main

        self._sidebar_sep = ttk.Separator(main, orient="vertical")
        self._sidebar_sep.grid(row=0, column=1, sticky="ns")
        self._sidebar = ttk.Frame(main, padding=(12, 10, 10, 10), width=390)
        sidebar = self._sidebar
        sidebar.grid(row=0, column=2, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.rowconfigure(1, weight=1)
        sidebar.columnconfigure(0, weight=1)

        header = ttk.Frame(sidebar)
        header.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        ttk.Label(header, text="Narration", font=("DejaVu Sans", 11, "bold")).pack(
            side="left"
        )
        ttk.Label(
            header,
            textvariable=self._script_count_var,
            style="Muted.TLabel",
        ).pack(side="right")

        tree_frame = ttk.Frame(sidebar)
        tree_frame.grid(row=1, column=0, columnspan=2, sticky="nsew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)
        self._tree = ttk.Treeview(
            tree_frame,
            columns=("time", "page", "tag", "text"),
            show="headings",
            selectmode="browse",
        )
        self._tree.heading("time", text="Time")
        self._tree.heading("page", text="Pg")
        self._tree.heading("tag", text="Tag")
        self._tree.heading("text", text="Narration")
        self._tree.column("time", width=50, minwidth=46, stretch=False, anchor="w")
        self._tree.column("page", width=28, minwidth=26, stretch=False, anchor="center")
        self._tree.column("tag", width=82, minwidth=50, stretch=False, anchor="w")
        self._tree.column("text", width=192, minwidth=130, stretch=True, anchor="w")
        tree_scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=tree_scroll.set)
        self._tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll.grid(row=0, column=1, sticky="ns")
        self._tree.tag_configure("current", background="#fff0b6", foreground=INK)
        self._tree.tag_configure("invalid", foreground="#a52a2a")
        self._tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self._tree.bind("<Double-1>", self._on_tree_double_click)

        detail_frame = ttk.Frame(sidebar)
        detail_frame.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(9, 0))
        detail_frame.columnconfigure(0, weight=1)
        ttk.Label(
            detail_frame,
            textvariable=self._detail_heading,
            font=("DejaVu Sans", 10, "bold"),
        ).grid(row=0, column=0, sticky="w")
        ttk.Label(
            detail_frame,
            textvariable=self._detail_target,
            style="Muted.TLabel",
            wraplength=350,
            justify="left",
        ).grid(row=1, column=0, sticky="w", pady=(2, 5))
        self._detail_text = tk.Text(
            detail_frame,
            height=6,
            wrap="word",
            relief="flat",
            borderwidth=0,
            background=TREE_BG,
            foreground=INK,
            padx=9,
            pady=7,
            font=("DejaVu Sans", 10),
            cursor="arrow",
        )
        self._detail_text.grid(row=2, column=0, sticky="ew")
        self._detail_text.configure(state="disabled")
        self._detail_text.bind("<Button-1>", lambda event: "break")

        self._play_cue_btn = ttk.Button(
            detail_frame,
            text="Play from this cue",
            command=self._play_selected_cue,
        )
        self._play_cue_btn.grid(row=3, column=0, sticky="ew", pady=(8, 4))
        ttk.Label(
            detail_frame,
            text="Double-click a cue to jump there.",
            style="Muted.TLabel",
        ).grid(row=4, column=0, sticky="w")

        self._progress = ttk.Progressbar(
            self, mode="determinate", style="Horizontal.TProgressbar"
        )
        status = ttk.Frame(self, style="Status.TFrame", padding=(10, 5))
        status.grid(row=4, column=0, sticky="ew")
        status.columnconfigure(0, weight=1)
        self._status_label = ttk.Label(
            status,
            textvariable=self._status_var,
            style="Toolbar.TLabel",
            anchor="w",
        )
        self._status_label.grid(row=0, column=0, sticky="ew")
        self._progress.grid(row=0, column=1, sticky="e", padx=(8, 10))
        self._progress.grid_remove()
        self._voice_label = ttk.Label(
            status,
            textvariable=self._voice_var,
            style="ToolbarMuted.TLabel",
            anchor="e",
        )
        self._voice_label.grid(row=0, column=2, sticky="e")

        self._empty_state = tk.Frame(self._viewer, bg="#20242a")
        tk.Label(
            self._empty_state,
            text="Open a PDF and a narration script",
            bg="#20242a",
            fg="#efe8da",
            font=("DejaVu Sans", 15, "bold"),
        ).pack(pady=(0, 6))
        tk.Label(
            self._empty_state,
            text="Use the buttons above. The sample in examples/ is a good start.",
            bg="#20242a",
            fg="#b8b2a6",
            font=("DejaVu Sans", 10),
        ).pack()
        self._empty_state.place(relx=0.5, rely=0.5, anchor="center")

        self._refresh_controls()

    def _bind_keys(self) -> None:
        self.bind("<space>", self._on_space)
        self.bind("<Escape>", self._on_escape)
        self.bind("<F11>", lambda event: self._toggle_fullscreen())
        self.bind("<Control-b>", lambda event: self._toggle_sidebar())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_window_leave)
        self.bind("<Left>", self._on_left_right)
        self.bind("<Right>", self._on_left_right)
        self.bind("<Prior>", lambda event: self._previous_page())
        self.bind("<Next>", lambda event: self._next_page())
        self.bind("<Control-o>", lambda event: self._open_pdf_dialog())
        self.bind("<Control-O>", lambda event: self._open_pdf_dialog())
        self.bind("<Control-Shift-O>", lambda event: self._open_script_dialog())
        self.bind("<Control-Shift-o>", lambda event: self._open_script_dialog())
        self.bind("<Control-f>", lambda event: self._fit_width())
        for sequence in (
            "<Control-plus>",
            "<Control-Shift-plus>",
            "<Control-equal>",
            "<Control-KP_Add>",
        ):
            self.bind(sequence, lambda event: self._zoom_from_key(1))
        for sequence in (
            "<Control-minus>",
            "<Control-KP_Subtract>",
        ):
            self.bind(sequence, lambda event: self._zoom_from_key(-1))
        self.bind("<Control-Left>", lambda event: self._skip(-1))
        self.bind("<Control-Right>", lambda event: self._skip(1))
        self.bind("<Control-q>", lambda event: self._on_close())

    # ---------------------------------------------------------- window chrome
    def _on_escape(self, event=None):
        if self._fullscreen:
            self._exit_fullscreen()
        else:
            self._stop_playback()
        return "break"

    def _toggle_fullscreen(self) -> None:
        if self._fullscreen:
            self._exit_fullscreen()
        else:
            self._enter_fullscreen()

    def _enter_fullscreen(self) -> None:
        if self._fullscreen:
            return
        self._cancel_geometry_restore()
        self._restore_geometry = self.geometry()
        self._fullscreen = True
        try:
            self.attributes("-fullscreen", True)
        except tk.TclError:
            self._fullscreen = False
            self._restore_geometry = None
            return
        if self._menubar is not None:
            try:
                self.configure(menu="")
            except tk.TclError:
                pass
        self._fullscreen_text.set("Exit full screen")
        self._set_top_chrome_visible(False)
        self._set_status(
            "Full screen. Move the pointer to the top edge for controls; "
            "press Esc to exit."
        )

    def _exit_fullscreen(self) -> None:
        if not self._fullscreen:
            return
        self._fullscreen = False
        try:
            self.attributes("-fullscreen", False)
        except tk.TclError:
            pass
        if self._menubar is not None:
            try:
                self.configure(menu=self._menubar)
            except tk.TclError:
                pass
        restore_geometry = self._restore_geometry
        self._restore_geometry = None
        if restore_geometry:
            # The WM applies its own restore when the fullscreen attribute
            # changes; set the saved geometry after that transition settles.
            self._geometry_restore_job = self.after(
                150, lambda: self._restore_window_geometry(restore_geometry)
            )
        self._fullscreen_text.set("Full screen")
        self._cancel_chrome_hide()
        self._set_top_chrome_visible(True)
        self._set_status("Exited full screen.")

    def _restore_window_geometry(self, geometry: str) -> None:
        self._geometry_restore_job = None
        if self._fullscreen or self._closing:
            return
        try:
            self.geometry(geometry)
        except tk.TclError:
            return
        # Some window managers apply their own geometry just after the
        # fullscreen transition; set the saved geometry once more afterwards.
        self._geometry_restore_job = self.after(
            400, lambda: self._reapply_window_geometry(geometry)
        )

    def _reapply_window_geometry(self, geometry: str) -> None:
        self._geometry_restore_job = None
        if self._fullscreen or self._closing:
            return
        try:
            self.geometry(geometry)
        except tk.TclError:
            pass

    def _cancel_geometry_restore(self) -> None:
        if self._geometry_restore_job is not None:
            try:
                self.after_cancel(self._geometry_restore_job)
            except tk.TclError:
                pass
            self._geometry_restore_job = None

    def _set_top_chrome_visible(self, visible: bool) -> None:
        if visible == self._top_chrome_visible:
            return
        if visible:
            self._toolbar.grid()
            self._transport.grid()
            self._top_sep.grid()
            self._top_chrome_visible = True
            self.after_idle(self._remember_chrome_height)
        else:
            self._remember_chrome_height()
            self._toolbar.grid_remove()
            self._transport.grid_remove()
            self._top_sep.grid_remove()
            self._top_chrome_visible = False
            self._cancel_chrome_hide()

    def _remember_chrome_height(self) -> None:
        if not self._top_chrome_visible:
            return
        height = (
            self._toolbar.winfo_height()
            + self._transport.winfo_height()
            + self._top_sep.winfo_height()
        )
        if height > 1:
            self._chrome_height = height

    def _chrome_visible_height(self) -> int:
        return max(self._chrome_height, 1)

    def _schedule_chrome_hide(self) -> None:
        if not self._fullscreen or not self._top_chrome_visible:
            return
        if self._chrome_hide_job is None:
            self._chrome_hide_job = self.after(
                450, self._hide_chrome_if_not_hovered
            )

    def _cancel_chrome_hide(self) -> None:
        if self._chrome_hide_job is not None:
            try:
                self.after_cancel(self._chrome_hide_job)
            except tk.TclError:
                pass
            self._chrome_hide_job = None

    def _hide_chrome_if_not_hovered(self) -> None:
        self._chrome_hide_job = None
        if not self._fullscreen or not self._top_chrome_visible:
            return
        try:
            pointer_x = self.winfo_pointerx() - self.winfo_rootx()
            pointer_y = self.winfo_pointery() - self.winfo_rooty()
        except tk.TclError:
            return
        inside_width = 0 <= pointer_x <= self.winfo_width()
        if inside_width and pointer_y <= self._chrome_visible_height() + 14:
            return
        self._set_top_chrome_visible(False)

    def _on_motion(self, event) -> None:
        if not self._fullscreen:
            return
        pointer_y = event.y_root - self.winfo_rooty()
        if pointer_y <= 10:
            self._cancel_chrome_hide()
            self._set_top_chrome_visible(True)
            return
        if not self._top_chrome_visible:
            return
        if pointer_y > self._chrome_visible_height() + 14:
            self._schedule_chrome_hide()
        else:
            self._cancel_chrome_hide()

    def _on_window_leave(self, event=None) -> None:
        if self._fullscreen and self._top_chrome_visible:
            self._schedule_chrome_hide()

    def _toggle_sidebar(self) -> None:
        self._set_sidebar_visible(not self._sidebar_visible)

    def _set_sidebar_visible(self, visible: bool) -> None:
        if visible == self._sidebar_visible:
            return
        self._sidebar_visible = visible
        if visible:
            self._sidebar_sep.grid()
            self._sidebar.grid()
            self._panel_text.set("Hide panel")
        else:
            self._sidebar.grid_remove()
            self._sidebar_sep.grid_remove()
            self._panel_text.set("Show panel")

    def _init_player(self) -> None:
        try:
            self._player = NarrationPlayer(
                on_cue=self._on_player_cue_thread,
                on_state=self._on_player_state_thread,
                on_error=self._on_player_error_thread,
            )
        except AudioUnavailable as exc:
            self._player = None
            self._player_error = str(exc)
            self._set_status(str(exc))
            self._voice_var.set("Voice: unavailable")
        self._refresh_controls()

    # ------------------------------------------------------------ initial files
    def _load_initial_files(self) -> None:
        if self._initial_pdf:
            self._load_pdf(self._initial_pdf, show_errors=True, auto_prepare=False)
        if self._initial_script:
            self._load_script(self._initial_script, show_errors=True, auto_prepare=False)
        if self._initial_pdf and self._initial_script:
            if self.pdf_path is not None and self.script is not None:
                # Launched with a pair on the command line: treat that as the
                # user asking to hear it, and start once the voice is ready.
                self._start_preparation(manual=False, autoplay=0)
        elif not self.pdf_path and not self.script:
            self._set_status(
                "Open a PDF and a timestamped .txt script, or run the example "
                "from examples/."
            )

    # ------------------------------------------------------------------ files
    def _open_pdf_dialog(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="Open PDF",
            filetypes=[("PDF documents", "*.pdf"), ("All files", "*.*")],
        )
        if path:
            self._load_pdf(path, show_errors=True)

    def _open_script_dialog(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="Open narration script",
            filetypes=[
                ("Text files", "*.txt"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self._load_script(path, show_errors=True)

    def _load_pdf(
        self,
        path: str | Path,
        *,
        show_errors: bool,
        auto_prepare: bool = True,
    ) -> bool:
        path = Path(path)
        if not path.is_file():
            if show_errors:
                messagebox.showerror(APP_NAME, f"PDF not found:\n{path}", parent=self)
            return False
        self._invalidate_media()
        try:
            self._viewer.open_pdf(path)
        except PdfDocumentError as exc:
            if show_errors:
                messagebox.showerror(APP_NAME, str(exc), parent=self)
            self._set_status(str(exc))
            return False

        self.pdf_path = path
        if self._empty_state is not None:
            self._empty_state.place_forget()
        self._on_page_changed(0)
        self._update_title()
        if self.script is not None:
            self._validate_script_pages()
            self._show_cue(self._selected_cue_index, show_status=False)
            if auto_prepare:
                self._start_preparation(manual=False)
        else:
            self._set_status(f"Opened {path.name}. Now open a narration script.")
        self._refresh_controls()
        return True

    def _load_script(
        self,
        path: str | Path,
        *,
        show_errors: bool,
        auto_prepare: bool = True,
    ) -> bool:
        path = Path(path)
        try:
            text = path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            message = f"Could not read script:\n{exc}"
            if show_errors:
                messagebox.showerror(APP_NAME, message, parent=self)
            self._set_status(message)
            return False
        try:
            script = parse_script(text)
        except ScriptError as exc:
            message = f"Could not parse {path.name}:\n\n{exc}"
            if show_errors:
                messagebox.showerror(APP_NAME, message, parent=self)
            self._set_status(str(exc))
            return False

        self._invalidate_media()
        self.script = script
        self.script_path = path
        self._selected_cue_index = 0
        self._current_cue_index = -1
        self._invalid_cues.clear()
        self._populate_tree()
        self._update_tag_hint()
        self._update_title()
        if self.pdf_path is not None:
            self._validate_script_pages()
            self._show_cue(0, show_status=False)
            if auto_prepare:
                self._start_preparation(manual=False)
        else:
            self._update_detail(0)
            self._set_status(
                f"Loaded {len(script.cues)} cue(s) from {path.name}. "
                "Now open the PDF."
            )
        if script.warnings:
            self._set_status("; ".join(script.warnings))
        self._refresh_controls()
        return True

    def _reload_script(self) -> None:
        if self.script_path is not None:
            self._load_script(self.script_path, show_errors=True)

    def _update_title(self) -> None:
        parts = [APP_NAME]
        if self.pdf_path:
            parts.append(self.pdf_path.name)
        if self.script_path:
            parts.append(self.script_path.name)
        self.title(" — ".join(parts))

    # ------------------------------------------------------------- narration
    def _populate_tree(self) -> None:
        self._updating_tree = True
        try:
            for item in self._tree.get_children():
                self._tree.delete(item)
            if self.script is None:
                self._script_count_var.set("")
                return
            for index, cue in enumerate(self.script.cues):
                tags = []
                if index in self._invalid_cues:
                    tags.append("invalid")
                self._tree.insert(
                    "",
                    "end",
                    iid=str(index),
                    values=(
                        cue.timestamp_label,
                        str(cue.page),
                        cue.tag or "",
                        _one_line(cue.narration),
                    ),
                    tags=tuple(tags),
                )
            if self.script.cues:
                self._tree.selection_set("0")
                self._tree.focus("0")
                self._tree.see("0")
            self._script_count_var.set(f"{len(self.script.cues)} cues")
        finally:
            self._updating_tree = False

    def _update_tag_hint(self) -> None:
        if self.script is None:
            self._tag_hint_var.set(
                "Use [tag: Name] to make Go / Go back skip sections."
            )
            return
        tagged = sum(1 for cue in self.script.cues if cue.tag)
        if tagged:
            noun = "cue" if tagged == 1 else "cues"
            self._tag_hint_var.set(
                f"{tagged} tagged {noun} · Go / Go back jump between tags."
            )
        else:
            self._tag_hint_var.set(
                "No tags · add [tag: Name] for Go / Go back."
            )

    def _validate_script_pages(self) -> None:
        self._invalid_cues.clear()
        if self.script is None or self.pdf_path is None:
            return
        page_count = self._viewer.page_count
        problems = []
        for index, cue in enumerate(self.script.cues):
            if cue.page < 1 or cue.page > page_count:
                self._invalid_cues.add(index)
                problems.append(
                    f"cue {index + 1} refers to page {cue.page}; "
                    f"this PDF has {page_count} page(s)"
                )
        # Refresh row colors without disturbing the current selection.
        for index, cue in enumerate(self.script.cues):
            item = str(index)
            if not self._tree.exists(item):
                continue
            tags = ["invalid"] if index in self._invalid_cues else []
            if index == self._selected_cue_index:
                tags.append("current")
            self._tree.item(item, tags=tuple(tags))
        if problems:
            message = "Some cues reference pages outside this PDF:\n\n" + "\n".join(
                problems[:6]
            )
            if len(problems) > 6:
                message += f"\n…and {len(problems) - 6} more."
            message += "\n\nThose cues will not play until the script is corrected."
            self._set_status("The script has out-of-range page numbers.")
            messagebox.showwarning(APP_NAME, message, parent=self)

    def _on_tree_select(self, event=None) -> None:
        selection = self._tree.selection()
        if not selection:
            return
        try:
            index = int(selection[0])
        except ValueError:
            return
        self._selected_cue_index = index
        self._update_detail(index)
        self._refresh_controls()
        if self._updating_tree:
            return
        if self._player_state in ("playing", "paused") or self._preparing:
            return
        if self.script is not None:
            self._show_cue(index, show_status=True, set_selection=False)

    def _on_tree_double_click(self, event=None) -> None:
        self._play_selected_cue()

    def _update_detail(self, index: int) -> None:
        if self.script is None or not (0 <= index < len(self.script.cues)):
            self._detail_heading.set("No cue selected")
            self._detail_target.set("")
            self._set_detail_text("")
            return
        cue = self.script.cues[index]
        self._detail_heading.set(
            f"Cue {cue.number}   ·   {cue.timestamp_label}   ·   Page {cue.page}"
        )
        target = _target_label(cue.highlight)
        if cue.tag:
            target = f"Tag: {cue.tag}\n{target}"
        self._detail_target.set(target)
        display = re.sub(
            r"\{\s*(?:pause|break)\s*[:=]\s*\d+(?:\.\d+)?\s*(?:ms|s)?\s*\}",
            " … ",
            cue.narration,
        )
        self._set_detail_text(display.strip())

    def _set_detail_text(self, text: str) -> None:
        self._detail_text.configure(state="normal")
        self._detail_text.delete("1.0", "end")
        self._detail_text.insert("1.0", text)
        self._detail_text.configure(state="disabled")

    def _show_cue(
        self,
        index: int,
        *,
        show_status: bool,
        set_selection: bool = True,
    ) -> None:
        if self.script is None or not (0 <= index < len(self.script.cues)):
            return
        cue = self.script.cues[index]
        self._selected_cue_index = index
        self._current_cue_index = index
        self._update_detail(index)
        self._refresh_controls()
        if set_selection and self._tree.exists(str(index)):
            self._updating_tree = True
            try:
                self._tree.selection_set(str(index))
                self._tree.focus(str(index))
                self._tree.see(str(index))
            finally:
                self._updating_tree = False
            self._mark_current_row(index)
        if self._viewer.page_count == 0:
            return
        if not (1 <= cue.page <= self._viewer.page_count):
            self._set_status(
                f"Cue {cue.number} refers to page {cue.page}, but the PDF has "
                f"{self._viewer.page_count} pages."
            )
            return
        self._highlight_warning = None
        self._refresh_status()
        self._viewer.show_page(cue.page - 1, target=cue.highlight)
        if show_status:
            self._set_status(
                f"Cue {cue.number} of {len(self.script.cues)} · "
                f"{cue.timestamp_label} · Page {cue.page}"
            )

    def _mark_current_row(self, index: int) -> None:
        if self.script is None:
            return
        for row, _cue in enumerate(self.script.cues):
            item = str(row)
            if not self._tree.exists(item):
                continue
            tags = []
            if row in self._invalid_cues:
                tags.append("invalid")
            if row == index:
                tags.append("current")
            self._tree.item(item, tags=tuple(tags))

    # ------------------------------------------------------------- playback
    def _toggle_play(self) -> None:
        if self._player_state == "playing":
            self._pause_playback()
        else:
            self._play_or_resume()

    def _play_or_resume(self) -> None:
        if self._player_state == "playing":
            return
        if self._player_state == "paused":
            if self._player:
                self._player.resume()
            self._player_state = "playing"
            self._set_status("Playing.")
            self._refresh_controls()
            return
        if self._preparing:
            self._autoplay_after_prepare = 0
            self._set_status("Voice is being prepared; playback will start shortly.")
            return
        if not self._can_play():
            return
        if self._assets is None:
            self._start_preparation(manual=True, autoplay=0)
            return
        self._start_playback(0)

    def _pause_playback(self) -> None:
        if self._player_state != "playing":
            return
        if self._player:
            self._player.pause()
        self._player_state = "paused"
        self._set_status("Paused.")
        self._refresh_controls()

    def _skip_target(self, direction: int) -> int | None:
        if self.script is None or not self.script.cues:
            return None
        tagged = [
            index for index, cue in enumerate(self.script.cues) if cue.tag
        ]
        sequence = tagged or list(range(len(self.script.cues)))
        if self._player_state in ("playing", "paused"):
            anchor = self._current_cue_index
        else:
            anchor = self._selected_cue_index
        if direction > 0:
            for index in sequence:
                if index > anchor:
                    return index
        else:
            for index in reversed(sequence):
                if index < anchor:
                    return index
        return None

    def _skip(self, direction: int) -> None:
        if self.script is None or self.pdf_path is None:
            return
        target = self._skip_target(direction)
        if target is None:
            if any(cue.tag for cue in self.script.cues):
                self._set_status("No further tagged cues in that direction.")
            else:
                self._set_status("No further cues in that direction.")
            return

        was_paused = self._player_state == "paused"
        if self._player_state in ("playing", "paused"):
            self._stop_playback(announce=False)
        cue = self.script.cues[target]
        self._show_cue(target, show_status=False)

        if self._player is None:
            self._set_status(
                f"Cue {cue.number} of {len(self.script.cues)} · "
                f"{cue.timestamp_label} · Page {cue.page}"
            )
            self._refresh_controls()
            return

        if self._assets is None:
            if self._preparing:
                self._autoplay_after_prepare = target
                self._set_status(
                    f"Jumped to cue {cue.number}; playback will start when "
                    "the voice is ready."
                )
            else:
                self._start_preparation(manual=True, autoplay=target)
            self._refresh_controls()
            return

        self._start_playback(target, start_paused=was_paused)

    def _play_selected_cue(self) -> None:
        if not self._can_play():
            return
        index = self._selected_cue_index
        if self._preparing:
            self._autoplay_after_prepare = index
            self._set_status("Voice is being prepared; playback will start shortly.")
            return
        if self._assets is None:
            self._start_preparation(manual=True, autoplay=index)
            return
        if self._player_state in ("playing", "paused"):
            self._stop_playback(announce=False)
        self._start_playback(index)

    def _can_play(self) -> bool:
        if self._player is None:
            messagebox.showerror(
                APP_NAME,
                self._player_error or "Audio playback is not available.",
                parent=self,
            )
            return False
        if self.pdf_path is None:
            messagebox.showwarning(APP_NAME, "Open a PDF first.", parent=self)
            return False
        if self.script is None:
            messagebox.showwarning(
                APP_NAME, "Open a numbered narration script first.", parent=self
            )
            return False
        return True

    def _start_playback(self, start_index: int, *, start_paused: bool = False) -> None:
        if self._player is None or self.script is None or self._assets is None:
            return
        if start_index >= len(self.script.cues):
            start_index = 0
        for index, cue in enumerate(self.script.cues):
            if index < start_index:
                continue
            if not (1 <= cue.page <= self._viewer.page_count):
                messagebox.showerror(
                    APP_NAME,
                    f"Cue {cue.number} refers to page {cue.page}, but the PDF has "
                    f"{self._viewer.page_count} pages.\n\nFix the script and reload it.",
                    parent=self,
                )
                return
        self._player_state = "paused" if start_paused else "playing"
        self._current_cue_index = start_index
        self._refresh_controls()
        try:
            self._player.start(
                self.script.cues,
                self._assets,
                start_index=start_index,
                respect_timestamps=self._timestamps_var.get(),
                start_paused=start_paused,
            )
        except Exception as exc:
            self._player_state = "idle"
            self._play_text.set("Play")
            self._refresh_controls()
            messagebox.showerror(APP_NAME, f"Could not start playback:\n{exc}", parent=self)

    def _stop_playback(self, announce: bool = True) -> None:
        if self._player is not None:
            self._player.stop()
        self._player_state = "idle"
        self._autoplay_after_prepare = None
        self._play_text.set("Play")
        if announce:
            self._set_status("Stopped.")
        self._refresh_controls()

    def _timestamps_changed(self) -> None:
        if self._player_state in ("playing", "paused"):
            self._set_status(
                "Timestamp mode will change the next time playback starts."
            )

    def _on_player_cue_thread(self, session: int, index: int) -> None:
        self._put_ui(self._handle_player_cue, session, index)

    def _on_player_state_thread(self, session: int, state: str) -> None:
        self._put_ui(self._handle_player_state, session, state)

    def _on_player_error_thread(self, session: int, message: str) -> None:
        self._put_ui(self._handle_player_error, session, message)

    def _handle_player_cue(self, session: int, index: int) -> None:
        if self._player is None or session != self._player.session:
            return
        if self._player_state not in ("playing", "paused"):
            return
        if self.script is None or not (0 <= index < len(self.script.cues)):
            return
        cue = self.script.cues[index]
        self._show_cue(index, show_status=False, set_selection=True)
        verb = "Paused at" if self._player_state == "paused" else "Playing"
        tag = f" · {cue.tag}" if cue.tag else ""
        self._set_status(
            f"{verb} cue {index + 1} of {len(self.script.cues)} · "
            f"{cue.timestamp_label} · Page {cue.page}{tag}"
        )

    def _handle_player_state(self, session: int, state: str) -> None:
        if self._player is None or session != self._player.session:
            return
        if state == "playing":
            self._player_state = "playing"
        elif state == "paused":
            self._player_state = "paused"
        elif state in ("stopped", "finished"):
            self._player_state = "idle"
            self._play_text.set("Play")
            if state == "finished":
                self._set_status("Finished.")
        self._refresh_controls()

    def _handle_player_error(self, session: int, message: str) -> None:
        if self._player is None or session != self._player.session:
            return
        self._player_state = "idle"
        self._play_text.set("Play")
        self._refresh_controls()
        self._set_status(f"Playback error: {message}")
        messagebox.showerror(APP_NAME, f"Playback error:\n{message}", parent=self)

    # --------------------------------------------------------------- speech
    def _start_preparation(
        self,
        *,
        manual: bool,
        autoplay: int | None = None,
    ) -> None:
        if self.script is None or self.pdf_path is None or self._player is None:
            return
        if self._preparing:
            return
        self._invalidate_preparation_only()
        self._prepare_token += 1
        token = self._prepare_token
        self._prepare_cancel = threading.Event()
        self._prepare_manual = manual
        self._autoplay_after_prepare = autoplay
        self._assets = None
        self._preparing = True
        self._set_status("Preparing narration voice…")
        self._progress.configure(maximum=max(1, self._total_segments()), value=0)
        self._progress.grid()
        self._set_voice_default()
        self._refresh_controls()

        cues = list(self.script.cues)
        cancel_event = self._prepare_cancel

        def progress_callback(done: int, total: int, message: str) -> None:
            self._put_ui(self._update_prep_progress, token, done, total, message)

        def worker() -> None:
            try:
                prepared = self._preparer.prepare(
                    cues,
                    cancel_event=cancel_event,
                    progress=progress_callback,
                )
            except PreparationCancelled:
                return
            except SpeechError as exc:
                self._put_ui(self._prep_failed, token, str(exc), manual)
            except Exception as exc:  # pragma: no cover - unexpected backend issue
                self._put_ui(self._prep_failed, token, str(exc), manual)
            else:
                self._put_ui(self._prep_ready, token, prepared, manual)

        threading.Thread(
            target=worker,
            name=f"narrator-prepare-{token}",
            daemon=True,
        ).start()

    def _update_prep_progress(
        self, token: int, done: int, total: int, message: str
    ) -> None:
        if token != self._prepare_token or not self._preparing:
            return
        self._progress.configure(maximum=max(1, total), value=done)
        if total > 0:
            self._set_status(f"Preparing narration voice · {done}/{total}")

    def _prep_ready(
        self, token: int, prepared: PreparedSpeech, manual: bool
    ) -> None:
        if token != self._prepare_token:
            return
        self._preparing = False
        self._progress.grid_remove()
        self._assets = prepared.assets
        if prepared.backend == "edge":
            self._voice_var.set("Voice: online neural voice")
        else:
            self._voice_var.set("Voice: offline system voice")
        if prepared.warning:
            print(prepared.warning)
            self._set_status(
                "Voice ready with offline fallback. " + prepared.warning
            )
        else:
            self._set_status("Voice ready. Press Play or click a cue.")
        autoplay = self._autoplay_after_prepare
        self._autoplay_after_prepare = None
        self._refresh_controls()
        if autoplay is not None:
            self.after(10, lambda: self._start_playback(autoplay))

    def _prep_failed(self, token: int, message: str, manual: bool) -> None:
        if token != self._prepare_token:
            return
        self._preparing = False
        self._progress.grid_remove()
        self._assets = None
        self._voice_var.set("Voice: not ready")
        self._autoplay_after_prepare = None
        self._set_status(f"Voice preparation failed: {message}")
        self._refresh_controls()
        if manual:
            messagebox.showerror(
                APP_NAME,
                "Voice preparation failed:\n\n"
                f"{message}\n\nTry again, or run with --engine system for the "
                "offline voice.",
                parent=self,
            )

    def _invalidate_preparation_only(self) -> None:
        if self._prepare_cancel is not None:
            self._prepare_cancel.set()
            self._prepare_cancel = None
        self._prepare_token += 1
        self._preparing = False
        self._autoplay_after_prepare = None
        self._progress.grid_remove()

    def _invalidate_media(self) -> None:
        self._invalidate_preparation_only()
        if self._player is not None:
            self._player.stop()
        self._player_state = "idle"
        self._play_text.set("Play")
        self._assets = None
        self._current_cue_index = -1
        self._voice_var.set("")
        self._refresh_controls()

    def _total_segments(self) -> int:
        if self.script is None:
            return 0
        return sum(len(cue.segments) for cue in self.script.cues)

    def _set_voice_default(self) -> None:
        self._voice_var.set("Voice: preparing…")

    # --------------------------------------------------------------- viewer
    def _on_page_changed(self, page_index: int) -> None:
        page_count = self._viewer.page_count
        if page_count:
            self._page_var.set(f"Page {page_index + 1} / {page_count}")
        else:
            self._page_var.set("Page – / –")
        self._refresh_controls()

    def _on_view_changed(self, label: str) -> None:
        self._zoom_var.set(label)

    def _on_highlight_message(self, message: str | None) -> None:
        self._highlight_warning = message
        self._refresh_status()

    def _previous_page(self) -> None:
        if self._viewer.page_count:
            self._viewer.previous_page()

    def _next_page(self) -> None:
        if self._viewer.page_count:
            self._viewer.next_page()

    def _fit_width(self) -> None:
        if self._viewer.page_count:
            self._viewer.fit_width()

    def _zoom(self, direction: int) -> None:
        if not self._viewer.page_count:
            return
        if direction > 0:
            self._viewer.zoom_in()
        else:
            self._viewer.zoom_out()

    def _zoom_from_key(self, direction: int) -> str:
        self._zoom(direction)
        return "break"

    def _on_left_right(self, event) -> str | None:
        widget = self.focus_get()
        if isinstance(widget, (tk.Entry, tk.Text, ttk.Entry, ttk.Treeview)):
            return None
        if event.keysym == "Left":
            self._previous_page()
        else:
            self._next_page()
        return "break"

    def _on_space(self, event) -> str | None:
        widget = self.focus_get()
        if isinstance(
            widget,
            (tk.Entry, tk.Text, ttk.Entry, ttk.Button, ttk.Checkbutton),
        ):
            return None
        self._toggle_play()
        return "break"

    # ---------------------------------------------------------------- status
    def _set_status(self, message: str) -> None:
        self._status_base = message
        self._refresh_status()

    def _refresh_status(self) -> None:
        if self._highlight_warning:
            self._status_var.set(f"Warning: {self._highlight_warning}")
        else:
            self._status_var.set(self._status_base)

    def _refresh_controls(self) -> None:
        has_doc = self._viewer.page_count > 0
        has_script = self.script is not None
        can_interact = has_doc and has_script and self._player is not None
        playing = self._player_state == "playing"
        paused = self._player_state == "paused"

        self._play_text.set("Resume" if paused else "Play")
        if self._preparing or playing:
            self._play_btn.configure(state="disabled")
        else:
            self._play_btn.configure(state="normal" if can_interact else "disabled")
        self._pause_btn.configure(
            state="normal"
            if playing and self._player is not None
            else "disabled"
        )
        self._play_cue_btn.configure(
            state="normal"
            if can_interact and not self._preparing
            else "disabled"
        )
        self._stop_btn.configure(
            state="normal"
            if (playing or paused) and self._player is not None
            else "disabled"
        )

        back_available = (
            has_doc and has_script and self._skip_target(-1) is not None
        )
        go_available = has_doc and has_script and self._skip_target(1) is not None
        self._back_btn.configure(state="normal" if back_available else "disabled")
        self._go_btn.configure(state="normal" if go_available else "disabled")

        prev_state = "normal" if self._viewer.page_index > 0 else "disabled"
        next_state = (
            "normal"
            if has_doc and self._viewer.page_index < self._viewer.page_count - 1
            else "disabled"
        )
        self._prev_btn.configure(state=prev_state)
        self._next_btn.configure(state=next_state)
        for button in (self._fit_btn, self._zoom_in_btn, self._zoom_out_btn):
            button.configure(state="normal" if has_doc else "disabled")
        self._timestamps_check.configure(state="normal" if has_script else "disabled")

    # --------------------------------------------------------------- dispatch
    def _put_ui(self, callback, *args) -> None:
        if not self._closing:
            self._ui_queue.put((callback, args))

    def _poll_ui_queue(self) -> None:
        if self._closing:
            return
        while True:
            try:
                callback, args = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback(*args)
            except Exception:
                import traceback

                traceback.print_exc()
        self._poll_job = self.after(60, self._poll_ui_queue)

    # ------------------------------------------------------------------ help
    def _show_help(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title("Script format & shortcuts")
        dialog.geometry("760x680")
        dialog.transient(self)
        frame = ttk.Frame(dialog, padding=12)
        frame.pack(fill="both", expand=True)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        text = tk.Text(
            frame,
            wrap="word",
            relief="flat",
            borderwidth=0,
            padx=12,
            pady=10,
            background=TREE_BG,
            foreground=INK,
            font=("DejaVu Sans Mono", 9),
        )
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        text.insert("1.0", SCRIPT_HELP)
        text.configure(state="disabled")
        ttk.Button(frame, text="Close", command=dialog.destroy).grid(
            row=1, column=0, columnspan=2, pady=(10, 0), sticky="e"
        )
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        dialog.focus_set()

    def _show_about(self) -> None:
        messagebox.showinfo(
            APP_NAME,
            "PDF Narrator\n\n"
            "A small local desktop reader that plays a timestamped narration "
            "script while highlighting matching text or regions in the PDF.\n\n"
            "Online voice: Microsoft Edge TTS via edge-tts.\n"
            "Offline fallback: pyttsx3 / espeak-ng.",
            parent=self,
        )

    # ------------------------------------------------------------------ close
    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._cancel_chrome_hide()
        self._cancel_geometry_restore()
        self._invalidate_preparation_only()
        if self._poll_job is not None:
            try:
                self.after_cancel(self._poll_job)
            except Exception:
                pass
        if self._player is not None:
            try:
                self._player.shutdown()
            except Exception:
                pass
        self._viewer.close_document()
        self.destroy()


def _one_line(text: str, limit: int = 160) -> str:
    text = re.sub(r"\{\s*(?:pause|break)\s*[:=]\s*\d+(?:\.\d+)?\s*(?:ms|s)?\s*\}", " … ", text)
    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def _target_label(highlight: Highlight | None) -> str:
    if highlight is None:
        return "No PDF highlight for this cue."
    if highlight.kind == "text" and highlight.text:
        text = re.sub(r"\s+", " ", highlight.text).strip()
        if len(text) > 80:
            text = text[:77].rstrip() + "…"
        return f'Text highlight: “{text}”'
    if highlight.kind == "rect":
        if highlight.normalized:
            return "Rectangle highlight (page-fraction coordinates)."
        return "Rectangle highlight (PDF point coordinates)."
    if highlight.kind == "page":
        return "Whole-page highlight."
    return "PDF highlight."
