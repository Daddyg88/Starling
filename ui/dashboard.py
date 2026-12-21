"""
The STARLING dashboard window (CustomTkinter).

This file only DRAWS things. What the settings are lives in ui/settings_model.py,
what colours are used lives in ui/theme.py, and what the Home page says lives in ui/status.py.
To change the look, edit theme.py. To add a setting, edit settings_model.py.
"""

import math
import random
import time
from pathlib import Path

from core.identity import assistant_name
from core.logger import get_logger
from ui import portraits, setup_check, ship_pictures
from ui import theme as T
from ui.lazy_rows import DELAY_MS, LazyRows
from ui.settings_model import SECTION_OF, SettingsModel
from ui.status import EventFeed, GUIDE_URL, collect_status, guide_box, header_data, home_data

log = get_logger("dashboard")

HOME_MIDDLE_MIN = 380               # the Home page's middle column (status tiles and the current system) never gets narrower than this
HOME_COMPACT_BELOW = 1040           # below this page width the ship status and quick actions move under the middle (0.96.291)
LAZY_PAGES = {"reactions"}          # pages with hundreds of rows: built when first opened, not before the window shows (0.96.288)

TEST_LINES = [
    "Systems check complete. I can hear myself, and I sound fantastic.",
    "This is how I sound right now, Commander. Adjust me until you are happy.",
]
STATUS_COLOURS = {"good": T.GOOD, "warn": T.WARN, "bad": T.BAD, "muted": T.MUTED}
REFRESH_MS = 1000
ASSETS = Path(__file__).resolve().parent / "assets"


def customtkinter_missing_message():
    return ("The dashboard needs the 'customtkinter' package.\n"
            "Double-click setup.bat again to install it, then run_dashboard.bat.")


class Dashboard:
    def __init__(self, app):
        import customtkinter as ctk
        self.ctk = ctk
        self.app = app
        if app.settings.get("app.smooth_window", True):
            # customtkinter re-measures and redraws every widget whenever the window crosses to a screen with a different
            # Windows scaling, which makes dragging between monitors laggy. Fixed scaling avoids that (text can look a little soft on a high-DPI screen).
            try:
                ctk.deactivate_automatic_dpi_awareness()
                ctk.set_widget_scaling(1.0)
                ctk.set_window_scaling(1.0)
            except Exception:
                log.exception("Could not switch the window to fixed scaling")
        self.model = SettingsModel(app.settings)
        self.feed = EventFeed(app.bus)
        self.page_frames = {}
        self.nav_buttons = {}
        self._advanced = {}               # model page id -> function that opens/closes its Advanced section
        self._advanced_keys = {}          # model page id -> keys under that Advanced section
        self._lazy = {}                   # long pages (page id -> LazyRows) that fill in when first opened, not at start-up
        self.current = None
        self._status_labels = []
        self._home_signature = None
        self._ship_shown = None
        self._ship_label = None
        self._ship_outline = None
        self._ship_images = {}
        self._galaxy_image = None
        self._status_pool = []
        self._feed_pool = []
        self._portrait_images = {}
        self._portrait_mood = None
        self._portrait_label = None
        self._portrait_frame = None
        self._mood_chip = None
        self._mood_score = None
        self._quote = random.choice(T.QUOTES)
        self._header_shown = {}
        self._home_widgets = {}
        self._event_rows = []
        self._busy_until = 0.0          # the window was just moved or resized: skip the 1-second refresh until it settles
        self._stars_job = None
        self._stars_size = (0, 0)

        ctk.set_appearance_mode("dark")
        self.root = ctk.CTk(fg_color=T.BG)
        self.root.title(assistant_name(app.settings).upper())
        self.root.geometry(T.WINDOW_SIZE)
        self.root.minsize(*T.MIN_SIZE)
        try:
            from ui.window_memory import WindowMemory
            self.window_memory = WindowMemory(self.root, app.settings)
            self.window_memory.restore()              # back on the screen she was last on
        except Exception:
            self.window_memory = None
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self._build_layout()
        try:
            from ui import game_front
            game_front.state_getter = lambda: app.state               # so every overlay can tell when a game screen is open
            from ui.bio_overlay import BioOverlay
            self.bio_overlay = BioOverlay(self.root, app.settings, lambda: app.state)
        except Exception:
            log.exception("The biology overlay could not start")
            self.bio_overlay = None
        try:
            from ui.red_alert_overlay import RedAlertOverlay
            self.red_alert_overlay = RedAlertOverlay(self.root, app.settings, lambda: bool(getattr(getattr(app, "red_alert", None), "active", False)),
                                                    tick=lambda: getattr(app, "red_alert", None) and app.red_alert.tick())
        except Exception:
            log.exception("The red alert glow could not start")
            self.red_alert_overlay = None
        try:
            from ui.hack_overlay import HackOverlay
            self.hack_overlay = HackOverlay(self.root, app.settings, lambda: getattr(app, "hack", None))
        except Exception:
            log.exception("The hack panel could not start")
            self.hack_overlay = None
        try:
            from ui.settlement_overlay import SettlementOverlay
            maps, view = getattr(app, "settlement_maps", None), getattr(app, "settlement_view", None)
            self.settlement_overlay = SettlementOverlay(self.root, app.settings, maps, view) if maps is not None and view is not None else None
        except Exception:
            log.exception("The settlement map could not start")
            self.settlement_overlay = None
        try:
            from ui.chat_pin_overlay import ChatPinOverlay
            self.chat_pin_overlay = ChatPinOverlay(self.root, app.settings, lambda: getattr(app, "chat_pin", None), lambda: getattr(app, "speech", None))
        except Exception:
            log.exception("The pinned comment overlay could not start")
            self.chat_pin_overlay = None
        try:
            from ui.chat_window import ChatWindow
            self.chat_window = ChatWindow(self.root, app.settings, lambda: getattr(app, "stream_chat", None), lambda: getattr(app, "chat_pin", None))
        except Exception:
            log.exception("The chat window could not start")
            self.chat_window = None
        try:
            from ui.route_overlay import RouteOverlay
            self.route_overlay = RouteOverlay(self.root, app.settings, lambda: app.state, lambda: app.route_follower,
                                              lambda: bool(getattr(app, "watcher", None) and app.watcher.void_compass_running()))
        except Exception:
            log.exception("The route map could not start")
            self.route_overlay = None
        try:
            from ui import game_watch
            self.game_watch = game_watch.GameWatch(lambda: app.state)
            self._watch_game()
        except Exception:
            log.exception("The game watcher could not start")
        try:
            from ui.hologram_window import HologramWindow, HologramFeed
            self.hologram_window = HologramWindow(self.root, app.settings, lambda getter: HologramFeed(app, getter))
        except Exception:
            log.exception("The hologram could not start")
            self.hologram_window = None
        self.root.bind("<Configure>", self._window_moved, add="+")
        self.root.after(300, self._set_window_icon)
        self.show("home" if app.settings.get("app.first_run_done", False) else "setup")      # first time: the checklist
        self.root.after(REFRESH_MS, self._tick)
        self.root.after(500, self._poll_ui_requests)

    # ------------------------------------------------------------------ layout
    def _font(self, size=None, bold=False, head=False):
        return self.ctk.CTkFont(family=T.HEAD_FONT if head else T.FONT, size=size or T.BODY_SIZE,
                                weight="bold" if bold else "normal")

    def _heading(self, parent, text):
        """A small spaced-out section title, like the labels on an instrument panel."""
        return self.ctk.CTkLabel(parent, text=" ".join(text.upper()),
                                 font=self._font(T.SMALL_SIZE, True, head=True), text_color=T.ACCENT, anchor="w")

    def _build_layout(self):
        ctk = self.ctk
        self.root.grid_columnconfigure(1, weight=1)
        self.root.grid_rowconfigure(0, weight=1)

        # left menu
        side = ctk.CTkFrame(self.root, width=T.SIDEBAR_WIDTH, corner_radius=0, fg_color=T.SIDEBAR,
                            border_width=0)
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_propagate(False)
        name = assistant_name(self.app.settings).upper()
        head = ctk.CTkFrame(side, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(20, 12))
        picture = self._logo_picture(48)
        if picture is not None:
            ctk.CTkLabel(head, image=picture, text="", width=48, height=48).grid(row=0, column=0, rowspan=2, padx=(0, 10))
        else:                                                              # no picture file: the drawn ring
            logo = ctk.CTkCanvas(head, width=48, height=48, bg=T.SIDEBAR, highlightthickness=0)
            logo.grid(row=0, column=0, rowspan=2, padx=(0, 10))
            self._draw_logo(logo)
        ctk.CTkLabel(head, text=" ".join(name), font=self._font(T.TITLE_SIZE - 2, True, head=True), text_color=T.TEXT).grid(
            row=0, column=1, sticky="w")
        ctk.CTkLabel(head, text="SHIP  COMPANION", font=self._font(T.SMALL_SIZE - 1, head=True), text_color=T.ACCENT).grid(
            row=1, column=1, sticky="w")
        ctk.CTkFrame(side, height=1, fg_color=T.BORDER, corner_radius=0).pack(fill="x", padx=16, pady=(0, 10))
        self.search_entry = ctk.CTkEntry(side, placeholder_text="\u2315  Search settings...", height=32, font=self._font(T.SMALL_SIZE), fg_color=T.PANEL,
                                         border_color=T.BORDER_GLOW, text_color=T.TEXT, corner_radius=8)
        self.search_entry.pack(fill="x", padx=12, pady=(0, 6))
        self.search_entry.bind("<KeyRelease>", self._search_typed)
        self._search_job = None
        menu = ctk.CTkScrollableFrame(side, fg_color="transparent", corner_radius=0)
        menu.pack(fill="both", expand=True, padx=(0, 2))
        entries = [(None, [("home", "Home")])] + [(title, [(p.id, p.title) for p in pages]) for title, pages in self.model.groups()]
        for group, items in entries:
            if group:
                ctk.CTkLabel(menu, text=" ".join(group.upper()), font=self._font(T.SMALL_SIZE - 2, True, head=True), text_color=T.ACCENT_DIM,
                             anchor="w").pack(fill="x", padx=16, pady=(10, 2))
            for page_id, title in items:
                icon = T.ICONS.get(page_id, "\u25C7")
                button = ctk.CTkButton(menu, text="%s   %s" % (icon, title), anchor="w", height=32, corner_radius=8,
                                       font=self._font(), fg_color="transparent", text_color=T.MUTED,
                                       hover_color=T.PANEL_HOVER, border_width=1, border_color=T.BORDER_GLOW,
                                       command=lambda i=page_id: self.show(i))
                button.pack(fill="x", padx=10, pady=1)
                self.nav_buttons[page_id] = button
        try:
            from core.app import APP_VERSION
            version = APP_VERSION.split(" ")[0]
        except Exception:
            version = ""
        if version:
            ctk.CTkLabel(side, text="v" + version, font=self._font(T.SMALL_SIZE - 1), text_color=T.BORDER_GLOW).pack(
                side="bottom", padx=20, pady=(0, 12), anchor="w")
        ctk.CTkLabel(side, text="A  SAFER  GALAXY\nT O G E T H E R", font=self._font(T.SMALL_SIZE - 2, head=True), text_color=T.MUTED,
                     justify="center").pack(side="bottom", pady=(0, 8))

        # right side: starfield banner, page area, save bar
        right = ctk.CTkFrame(self.root, fg_color=T.BG, corner_radius=0)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)

        self.banner = self.ctk.CTkCanvas(right, height=T.BANNER_HEIGHT, bg=T.BG, highlightthickness=0)
        self.banner.grid(row=0, column=0, sticky="ew")
        self.banner.bind("<Configure>", self._stars_soon)
        self._stars = [(random.random(), random.random(), random.choice((1, 1, 2)), random.choice((T.TEXT, T.MUTED, T.VIOLET, T.ACCENT)))
                       for _ in range(T.STAR_COUNT)]

        self.area = ctk.CTkFrame(right, fg_color=T.BG, corner_radius=0)
        self.area.grid(row=1, column=0, sticky="nsew", padx=24, pady=(4, 8))
        self.area.grid_columnconfigure(0, weight=1)
        self.area.grid_rowconfigure(0, weight=1)

        bar = ctk.CTkFrame(right, fg_color=T.SIDEBAR, corner_radius=0, height=56)
        bar.grid(row=2, column=0, sticky="ew")
        bar.grid_columnconfigure(0, weight=1)
        self.save_note = ctk.CTkLabel(bar, text="", font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w")
        self.save_note.grid(row=0, column=0, padx=20, pady=14, sticky="w")
        ctk.CTkLabel(bar, text="\u201C%s\u201D" % self._quote, font=self._font(T.SMALL_SIZE), text_color=T.MUTED).grid(
            row=0, column=1, padx=16, pady=14)
        ctk.CTkButton(bar, text="\u2699   SAVE SETTINGS", width=170, font=self._font(T.SMALL_SIZE + 1, True, head=True),
                      fg_color="transparent", border_width=1, border_color=T.ACCENT, hover_color=T.PANEL_HOVER, text_color=T.ACCENT,
                      corner_radius=6, command=self.save).grid(row=0, column=2, padx=(0, 20), pady=8)

        self._build_home()
        for page in self.model.sidebar_pages:
            self._build_page(page)

    def _stars_soon(self, event=None):
        """Redraw the starfield once the window has stopped changing size (drawing it 100 times a second made dragging sluggish)."""
        self._busy_until = time.monotonic() + 0.4
        size = (getattr(event, "width", 0), getattr(event, "height", 0))
        if event is not None and size == self._stars_size:
            return                                     # only moved, not resized: nothing to redraw
        if self._stars_job is not None:
            self.root.after_cancel(self._stars_job)
        self._stars_job = self.root.after(120, self._draw_stars)

    def _draw_stars(self, event=None):
        self._stars_job = None
        canvas = self.banner
        width, height = max(canvas.winfo_width(), 10), max(canvas.winfo_height(), 10)
        self._stars_size = (width, height)
        canvas.delete("all")
        for fx, fy, size, colour in self._stars:
            x, y = fx * width, fy * height
            canvas.create_oval(x, y, x + size, y + size, fill=colour, outline="")
            if size == 2 and colour == T.TEXT:                       # a few brighter stars get a little glint
                canvas.create_line(x - 4, y + 1, x + 6, y + 1, fill=T.BORDER_GLOW)
                canvas.create_line(x + 1, y - 4, x + 1, y + 6, fill=T.BORDER_GLOW)
        self._banner_title(canvas, width, height)

    def _banner_title(self, canvas, width=0, height=None):
        height = height or T.BANNER_HEIGHT
        page = self.current or "home"
        if page == "home":
            text = "WELCOME, COMMANDER"
            sub = "\u201C%s\u201D   \u2013   %s" % (self._quote, assistant_name(self.app.settings).title())
        elif page == "search":
            text, sub = "SEARCH", "Click Show on a result to jump to it"
        else:
            text = next((p.title for p in self.model.sidebar_pages if p.id == page), "").upper()
            sub = ""
        right = max(width - 24, 400)
        canvas.create_text(24, 12, text=T.TAGLINE, anchor="w", fill=T.ORANGE, font=(T.HEAD_FONT, T.SMALL_SIZE - 2))
        canvas.create_text(24, 38, text=text, anchor="w", fill=T.TEXT, font=(T.HEAD_FONT, T.TITLE_SIZE + 2, "bold"))
        if sub:
            canvas.create_text(24, 66, text=sub, anchor="w", fill=T.MUTED, font=(T.FONT, T.BODY_SIZE))
        # a thin instrument-panel line under the title, with end ticks
        y = max(height - 10, 50)
        canvas.create_line(24, y, right, y, fill=T.BORDER)
        canvas.create_line(24, y, 150, y, fill=T.ACCENT, width=2)
        canvas.create_line(24, y - 4, 24, y + 4, fill=T.ACCENT)
        canvas.create_line(right, y - 4, right, y + 4, fill=T.BORDER_GLOW)
        # top right: who and where, and the clocks
        canvas.create_text(right - 128, 26, text="", tags="hdr_cmdr", anchor="e", fill=T.TEXT, font=(T.HEAD_FONT, T.BODY_SIZE - 1, "bold"))
        canvas.create_text(right - 128, 50, text="", tags="hdr_sys", anchor="e", fill=T.ACCENT, font=(T.HEAD_FONT, T.SMALL_SIZE))
        canvas.create_line(right - 108, 14, right - 108, 62, fill=T.ORANGE)
        # the microphone box: lit green while she is listening to you
        canvas.create_rectangle(right - 470, 22, right - 330, 56, outline=T.BORDER, width=2, tags="hdr_micbox")
        canvas.create_text(right - 400, 39, text="", tags="hdr_mic", anchor="center", fill=T.MUTED, font=(T.HEAD_FONT, T.SMALL_SIZE, "bold"))
        box = guide_box(right)
        if box is not None:                                            # a link to the website guide, on every page
            canvas.create_rectangle(box[0], 22, box[1], 56, outline=T.ACCENT, width=2, tags="hdr_guidebox")
            canvas.create_text((box[0] + box[1]) / 2, 39, text="\u2197  WEBSITE GUIDE", tags="hdr_guide", anchor="center", fill=T.ACCENT,
                               font=(T.HEAD_FONT, T.SMALL_SIZE, "bold"))
            for tag in ("hdr_guidebox", "hdr_guide"):
                canvas.tag_bind(tag, "<Button-1>", lambda _e: self.open_guide())
                canvas.tag_bind(tag, "<Enter>", lambda _e: (canvas.configure(cursor="hand2"), canvas.itemconfigure("hdr_guidebox", outline=T.TEXT)))
                canvas.tag_bind(tag, "<Leave>", lambda _e: (canvas.configure(cursor=""), canvas.itemconfigure("hdr_guidebox", outline=T.ACCENT)))
        canvas.create_text(right, 26, text="", tags="hdr_time", anchor="e", fill=T.TEXT, font=(T.HEAD_FONT, T.BODY_SIZE - 1))
        canvas.create_text(right, 50, text="", tags="hdr_date", anchor="e", fill=T.MUTED, font=(T.HEAD_FONT, T.SMALL_SIZE))
        self._header_shown = {}
        self._update_header()

    def open_guide(self):
        """Opens the website guide in the browser."""
        import webbrowser
        try:
            webbrowser.open(GUIDE_URL)
        except Exception:
            log.info("Could not open the browser for the guide")

    def _update_header(self):
        """Commander, system, time and game date at the top right. Only changed words are sent to the window."""
        try:
            data = header_data(self.app)
        except Exception:
            return
        for tag, key in (("hdr_cmdr", "commander"), ("hdr_sys", "system"), ("hdr_time", "time"), ("hdr_date", "date")):
            if self._header_shown.get(tag) != data[key]:
                self._header_shown[tag] = data[key]
                self.banner.itemconfigure(tag, text=data[key])
        words, tone = data.get("mic", ("", "muted"))
        if self._header_shown.get("hdr_mic") != (words, tone):
            self._header_shown["hdr_mic"] = (words, tone)
            colour = STATUS_COLOURS.get(tone, T.MUTED)
            self.banner.itemconfigure("hdr_mic", text=("\u25CF  " if tone == "good" else "\u25CB  ") + words, fill=colour)
            self.banner.itemconfigure("hdr_micbox", outline=colour)

    def _logo_picture(self, size):
        """Her emblem for the top of the menu (ui/assets/starling_emblem_alpha.png). None if it can't be loaded."""
        try:
            from PIL import Image
            picture = Image.open(ASSETS / "starling_emblem_alpha.png")
            picture.load()
            self._logo_image = self.ctk.CTkImage(light_image=picture, dark_image=picture, size=(size, size))
            return self._logo_image
        except Exception:
            log.warning("Could not load the Starling emblem", exc_info=True)
            return None

    def _set_window_icon(self):
        """The window and taskbar icon (Windows). customtkinter sets its own icon a moment after start, so this runs later."""
        try:
            self.root.iconbitmap(str(ASSETS / "starling.ico"))
        except Exception:
            log.debug("Could not set the window icon", exc_info=True)

    @staticmethod
    def _draw_logo(canvas):
        """A small ring logo: a glowing blue circle with a bright gap."""
        canvas.create_oval(4, 4, 44, 44, outline=T.ACCENT_DIM, width=6)
        canvas.create_arc(4, 4, 44, 44, start=30, extent=280, style="arc", outline=T.ACCENT, width=4)
        canvas.create_oval(18, 18, 30, 30, outline=T.BORDER_GLOW, width=1)

    # ------------------------------------------------------------------ pages
    def _card(self, parent):
        return self.ctk.CTkFrame(parent, fg_color=T.PANEL, corner_radius=12, border_width=1, border_color=T.BORDER)

    def _build_home(self):
        """The Home page: her picture, three status tiles, the current system, ship status, recent events and quick actions."""
        ctk = self.ctk
        frame = ctk.CTkScrollableFrame(self.area, fg_color=T.BG, corner_radius=0)
        frame.grid_columnconfigure(0, weight=0)
        frame.grid_columnconfigure(1, weight=1, minsize=HOME_MIDDLE_MIN)
        frame.grid_columnconfigure(2, weight=0)
        self.page_frames["home"] = frame
        w = self._home_widgets

        self._build_avatar(frame)                                           # left, tall

        middle = ctk.CTkFrame(frame, fg_color=T.BG, corner_radius=0)         # middle top: tiles + current system
        middle.grid(row=0, column=1, sticky="nsew", padx=(14, 0))
        middle.grid_columnconfigure(0, weight=1)
        self._build_tiles(middle)
        self._build_system_card(middle)

        self._build_ship_card(frame)                                        # right top
        self._build_events_card(frame)                                      # middle bottom
        self._build_quick_actions(frame)                                    # right bottom
        w["ready"] = True
        self._home_compact = False
        try:
            frame.bind("<Configure>", lambda e: self._home_fit(getattr(e, "width", 0)), add="+")
        except Exception:
            log.debug("ignored error: could not watch the Home page width", exc_info=True)
        self._refresh_home()

    def _home_fit(self, width):
        """Narrow window: the ship status and quick actions drop underneath so the middle (tiles, current system) is never cut off."""
        w = self._home_widgets
        ship, quick = w.get("ship_card"), w.get("quick_card")
        if ship is None or quick is None or not width:
            return
        compact = self._home_compact
        if not compact and width < HOME_COMPACT_BELOW:
            compact = True
        elif compact and width > HOME_COMPACT_BELOW + 60:        # a gap, so it does not flicker while you drag the edge
            compact = False
        if compact == self._home_compact:
            return
        self._home_compact = compact
        try:
            if compact:
                ship.grid_configure(row=2, column=0, columnspan=2, sticky="ew", padx=(0, 0), pady=(14, 0))
                quick.grid_configure(row=3, column=0, columnspan=2, sticky="ew", padx=(0, 0), pady=(14, 0))
            else:
                ship.grid_configure(row=0, column=2, columnspan=1, sticky="nsew", padx=(14, 0), pady=(0, 0))
                quick.grid_configure(row=1, column=2, columnspan=1, sticky="nsew", padx=(14, 0), pady=(14, 0))
        except Exception:
            log.debug("ignored error: could not move the Home cards", exc_info=True)

    def _panel_title(self, parent, icon, text, colour=None, row=0, column=0, columnspan=1):
        label = self.ctk.CTkLabel(parent, text="%s   %s" % (icon, " ".join(text.upper()) if len(text) < 16 else text.upper()),
                                  font=self._font(T.SMALL_SIZE + 1, True, head=True), text_color=colour or T.ACCENT, anchor="w")
        label.grid(row=row, column=column, columnspan=columnspan, sticky="w", padx=18, pady=(14, 6))
        return label

    def _autowrap(self, card, *labels, margin=34, minimum=90):
        """Makes the words in a card wrap to the card's real width, so nothing is cut off when the window is small."""
        state = {"width": 0}

        def resize(event=None):
            width = max(minimum, (getattr(event, "width", 0) or card.winfo_width()) - margin)
            if abs(width - state["width"]) < 6:
                return
            state["width"] = width
            for label in labels:
                try:
                    label.configure(wraplength=width)
                except Exception:
                    pass
        try:
            card.bind("<Configure>", resize, add="+")
        except Exception:
            pass

    def _build_tiles(self, parent):
        ctk = self.ctk
        holder = ctk.CTkFrame(parent, fg_color=T.BG, corner_radius=0)
        holder.grid(row=0, column=0, sticky="ew")
        holder.grid_columnconfigure((0, 1, 2), weight=1, uniform="tile")
        self._home_widgets["tiles"] = []
        for index, (title, icon) in enumerate((("VOICE", "\u25C9"), ("HOTAS", "\u2316"), ("JOURNAL", "\u25A4"))):
            card = self._card(holder)
            card.grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else 8, 0))
            card.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(card, text=icon, font=self._font(T.TITLE_SIZE, True), text_color=T.ACCENT, width=34).grid(
                row=0, column=0, padx=(14, 4), pady=(12, 0))
            ctk.CTkLabel(card, text=title, font=self._font(T.BODY_SIZE, True, head=True), text_color=T.TEXT, anchor="w").grid(
                row=0, column=1, sticky="w", pady=(12, 0))
            status = ctk.CTkLabel(card, text="", font=self._font(T.SMALL_SIZE + 1, True, head=True), text_color=T.MUTED, anchor="w")
            status.grid(row=1, column=0, columnspan=2, sticky="w", padx=16, pady=(4, 0))
            sub = ctk.CTkLabel(card, text="", font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w", justify="left",
                               wraplength=110)
            sub.grid(row=2, column=0, columnspan=2, sticky="w", padx=16, pady=(2, 12))
            status.configure(wraplength=110, justify="left")
            self._autowrap(card, sub, status)
            self._home_widgets["tiles"].append((status, sub))

    def _build_system_card(self, parent):
        ctk = self.ctk
        card = self._card(parent)
        card.grid(row=1, column=0, sticky="ew", pady=(14, 0))
        card.grid_columnconfigure(0, weight=1)
        self._panel_title(card, "\u25CE", "Current system", T.ORANGE)
        self._home_widgets["system_name"] = ctk.CTkLabel(card, text="-", font=self._font(T.TITLE_SIZE - 2, True), text_color=T.TEXT, anchor="w")
        self._home_widgets["system_name"].grid(row=1, column=0, sticky="w", padx=18, pady=(2, 6))
        self._home_widgets["system_name"].configure(wraplength=240, justify="left")
        self._autowrap(card, self._home_widgets["system_name"], margin=210, minimum=140)
        facts = ctk.CTkFrame(card, fg_color="transparent")
        facts.grid(row=2, column=0, sticky="w", padx=18, pady=(0, 14))
        for index, (label, key) in enumerate((("SECURITY", "security"), ("ALLEGIANCE", "allegiance"), ("POPULATION", "population"))):
            ctk.CTkLabel(facts, text=label, font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w", width=110).grid(
                row=index, column=0, sticky="w", pady=2)
            value = ctk.CTkLabel(facts, text="-", font=self._font(T.BODY_SIZE), text_color=T.ORANGE if key == "security" else T.TEXT, anchor="w")
            value.grid(row=index, column=1, sticky="w", padx=(8, 0), pady=2)
            self._home_widgets["system_" + key] = value
        self._galaxy_picture(card)
        ctk.CTkButton(card, text="GALAXY MAP  \u2197", width=130, height=24, font=self._font(T.SMALL_SIZE - 1, True, head=True),
                      fg_color="transparent", text_color=T.ACCENT, hover_color=T.PANEL_HOVER, corner_radius=4,
                      command=self.open_system_map).grid(row=3, column=1, sticky="e", padx=(0, 14), pady=(0, 10))

    def _galaxy_picture(self, card):
        """The galaxy map picture (ui/assets/galaxy.jpg). If it cannot be loaded, a little drawn spiral is used instead."""
        ctk = self.ctk
        try:
            from PIL import Image
            picture = Image.open(portraits.ASSETS / "galaxy.jpg")
            picture.load()
            image = ctk.CTkImage(light_image=picture, dark_image=picture, size=(150, 150))
            self._galaxy_image = image                                  # keep a reference, or the picture disappears
            ctk.CTkLabel(card, text="", image=image, fg_color="transparent").grid(
                row=0, column=1, rowspan=3, padx=(0, 14), pady=(10, 4))
        except Exception:
            log.warning("Could not load the galaxy picture", exc_info=True)
            canvas = ctk.CTkCanvas(card, width=210, height=130, bg=T.PANEL, highlightthickness=0)
            canvas.grid(row=0, column=1, rowspan=3, padx=(0, 10), pady=6)
            self._draw_galaxy(canvas)

    @staticmethod
    def _draw_galaxy(canvas):
        """A little spiral galaxy made of dots (drawn once)."""
        rng = random.Random(7)
        cx, cy = 105, 65
        canvas.create_oval(cx - 14, cy - 8, cx + 14, cy + 8, fill=T.ACCENT_DIM, outline="")
        canvas.create_oval(cx - 6, cy - 4, cx + 6, cy + 4, fill=T.ORANGE, outline="")
        for arm in (0.0, math.pi):
            for i in range(90):
                t = i / 90.0
                angle = arm + t * 5.2
                radius = 8 + t * 82
                x = cx + radius * math.cos(angle) * 1.1 + rng.uniform(-4, 4)
                y = cy + radius * math.sin(angle) * 0.55 + rng.uniform(-3, 3)
                colour = rng.choice((T.ACCENT, T.ACCENT_DIM, T.VIOLET, T.TEXT))
                size = 2 if rng.random() < 0.25 else 1
                canvas.create_oval(x, y, x + size, y + size, fill=colour, outline="")

    def _build_ship_card(self, frame):
        ctk = self.ctk
        card = self._card(frame)
        card.grid(row=0, column=2, sticky="nsew", padx=(14, 0))
        card.grid_columnconfigure(0, weight=1)
        card.grid_columnconfigure(1, weight=0)
        self._panel_title(card, "\u2630", "Ship status", T.ACCENT, row=0, column=0)
        # the ship's name sits under the title (it used to share the title's line, which made the whole card about 390 px wide and squeezed the
        # Current system card in the middle at the normal window size). The progress bars are short for the same reason: they stretch to fit.
        self._home_widgets["ship_name"] = ctk.CTkLabel(card, text="-", font=self._font(T.BODY_SIZE), text_color=T.TEXT, anchor="w")
        self._home_widgets["ship_name"].grid(row=1, column=0, columnspan=2, sticky="w", padx=18, pady=(0, 6))
        self._home_widgets["ship_name"].configure(wraplength=250, justify="left")
        self._home_widgets["ship_card"] = card
        holder = ctk.CTkFrame(card, fg_color="transparent", width=270, height=100)
        holder.grid(row=2, column=0, columnspan=2, pady=(0, 6))
        holder.grid_propagate(False)
        holder.grid_columnconfigure(0, weight=1)
        holder.grid_rowconfigure(0, weight=1)
        self._ship_outline = ctk.CTkCanvas(holder, width=270, height=84, bg=T.PANEL, highlightthickness=0)
        self._ship_outline.grid(row=0, column=0)
        self._draw_ship(self._ship_outline)
        self._ship_label = ctk.CTkLabel(holder, text="", fg_color="transparent")     # shown instead of the outline when a picture exists
        self._ship_label.grid(row=0, column=0)
        self._ship_label.grid_remove()
        bars = ctk.CTkFrame(card, fg_color="transparent")
        bars.grid(row=3, column=0, columnspan=2, sticky="ew", padx=18)
        bars.grid_columnconfigure(1, weight=1)
        self._home_widgets["bars"] = {}
        for index, (label, key, colour) in enumerate((("FUEL", "fuel", T.ACCENT), ("HULL", "hull", T.ORANGE),
                                                      ("SHIELDS", "shields", T.ACCENT), ("CARGO", "cargo", T.ORANGE))):
            ctk.CTkLabel(bars, text=label, font=self._font(T.SMALL_SIZE + 1, False, head=True), text_color=T.TEXT, anchor="w", width=70).grid(
                row=index, column=0, sticky="w", pady=5)
            bar = ctk.CTkProgressBar(bars, width=60, height=9, corner_radius=4, fg_color=T.BG, progress_color=colour)
            bar.set(0)
            bar.grid(row=index, column=1, sticky="ew", padx=8, pady=5)
            value = ctk.CTkLabel(bars, text="-", font=self._font(T.SMALL_SIZE + 1), text_color=T.TEXT, anchor="e", width=70)
            value.grid(row=index, column=2, sticky="e", pady=5)
            self._home_widgets["bars"][key] = (bar, value)
        self._home_widgets["where"] = ctk.CTkLabel(card, text="", font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w")
        self._home_widgets["where"].grid(row=4, column=0, columnspan=2, sticky="w", padx=18, pady=(8, 14))

    @staticmethod
    def _draw_ship(canvas):
        """A simple orange outline of a ship (drawn once)."""
        outline = [(20, 56), (90, 40), (150, 18), (240, 12), (272, 26), (210, 34), (190, 44), (250, 52), (214, 64),
                   (130, 66), (70, 70)]
        canvas.create_polygon(outline, outline=T.ORANGE, fill="", width=2)
        canvas.create_line(90, 40, 130, 66, fill=T.ORANGE)
        canvas.create_line(150, 18, 190, 44, fill=T.ORANGE)
        canvas.create_line(240, 12, 214, 64, fill=T.ORANGE)
        canvas.create_oval(160, 22, 186, 34, outline=T.ACCENT, width=1)

    def _build_events_card(self, frame):
        ctk = self.ctk
        card = self._card(frame)
        card.grid(row=1, column=1, columnspan=1, sticky="nsew", padx=(14, 0), pady=(14, 0))
        card.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(0, weight=1)
        self._panel_title(top, "\u2630", "Recent events", T.ORANGE)
        ctk.CTkButton(top, text="CLEAR", width=64, height=24, font=self._font(T.SMALL_SIZE - 1, True, head=True), fg_color="transparent",
                      text_color=T.ACCENT, hover_color=T.PANEL_HOVER, corner_radius=4, command=self.clear_events).grid(
            row=0, column=1, padx=14, pady=(10, 0))
        self.feed_card = ctk.CTkFrame(card, fg_color="transparent")
        self.feed_card.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 12))
        self.feed_card.grid_columnconfigure(2, weight=1)

    def _build_quick_actions(self, frame):
        ctk = self.ctk
        card = self._card(frame)
        card.grid(row=1, column=2, sticky="nsew", padx=(14, 0), pady=(14, 0))
        card.grid_columnconfigure(0, weight=1)
        self._home_widgets["quick_card"] = card
        self._panel_title(card, "\u26A1", "Quick actions", T.ACCENT)
        for index, (icon, text, command) in enumerate((
                ("\u2692", "Plot Route", self.quick_plot), ("\u25A3", "Open Galaxy Map", self.quick_map),
                ("\u25C9", "Toggle Voice", self.quick_voice), ("\u25CE", "Check Systems", self.quick_check),
                ("\u25A4", "Read Journal", self.quick_journal))):
            ctk.CTkButton(card, text="%s     %s" % (icon, text), anchor="w", height=34, font=self._font(), fg_color=T.PANEL,
                          border_width=1, border_color=T.ACCENT_DIM, hover_color=T.PANEL_HOVER, text_color=T.TEXT, corner_radius=6,
                          command=command).grid(row=1 + index, column=0, sticky="ew", padx=14, pady=(0, 6))

    def _build_avatar(self, frame):
        """Her picture, framed in the colour of her mood. The pictures are in ui/assets/portraits/ (see the README there)."""
        ctk = self.ctk
        holder = ctk.CTkFrame(frame, fg_color=T.PANEL, corner_radius=12, border_width=2, border_color=T.MOOD_COLOURS["Neutral"])
        holder.grid(row=0, column=0, rowspan=2, sticky="n")
        self._portrait_frame = holder
        ctk.CTkLabel(holder, text=" ".join(assistant_name(self.app.settings).upper()), font=self._font(T.BODY_SIZE + 1, True, head=True),
                     text_color=T.ACCENT, anchor="w").pack(fill="x", padx=16, pady=(12, 6))
        self._portrait_label = ctk.CTkLabel(holder, text="", fg_color="transparent")
        self._portrait_label.pack(padx=12, pady=(0, 6))
        ctk.CTkLabel(holder, text="\u25CF  ONLINE", font=self._font(T.SMALL_SIZE, True, head=True), text_color=T.GOOD).pack()
        ctk.CTkLabel(holder, text="Your AI co-pilot", font=self._font(T.SMALL_SIZE), text_color=T.MUTED).pack()
        ctk.CTkLabel(holder, text="\u201CReady when you are,\nCommander.\u201D", font=self._font(T.SMALL_SIZE), text_color=T.MUTED,
                     justify="center").pack(pady=(8, 4))
        self._mood_chip = ctk.CTkLabel(holder, text="", font=self._font(T.SMALL_SIZE, True, head=True), text_color=T.MUTED)
        self._mood_chip.pack(pady=(4, 0))
        self._mood_score = ctk.CTkLabel(holder, text="", font=self._font(T.SMALL_SIZE), text_color=T.MUTED)
        self._mood_score.pack(pady=(0, 12))
        self._update_portrait()

    def _current_mood(self):
        mood = getattr(self.app, "mood", None)
        from personality.mood_engine import effective_mood, mood_mode
        if mood_mode(self.app.settings) != "auto" or mood is None:
            word = str(effective_mood(self.app.settings))
        else:
            word = str(mood.mood)
        return word if word in portraits.MOODS else "Neutral"

    def _portrait_image(self, path):
        """The picture as a window image, made once per file."""
        key = str(path)
        if key not in self._portrait_images:
            from PIL import Image
            picture = Image.open(path)
            picture.load()
            size = portraits.fit(picture.width, picture.height, *T.PORTRAIT_BOX)
            self._portrait_images[key] = self.ctk.CTkImage(light_image=picture, dark_image=picture, size=size)
        return self._portrait_images[key]

    def _update_portrait(self):
        """Show the picture for her current mood. Only touches the window when the mood changes."""
        if self._portrait_label is None:
            return
        mood = self._current_mood()
        if mood == self._portrait_mood:
            return
        self._portrait_mood = mood
        colour = T.MOOD_COLOURS.get(mood, T.ACCENT)
        try:
            path = portraits.portrait_for(mood)
            if path is not None:
                self._portrait_label.configure(image=self._portrait_image(path))
        except Exception:
            log.warning("Could not load her picture for %s", mood, exc_info=True)
        self._portrait_frame.configure(border_color=colour)
        self._mood_chip.configure(text="\u25CF  %s" % mood.upper(), text_color=colour)

    def _refresh_home(self):
        """Update the Home page in place. Widgets are re-used and only changed when their words change,
        so nothing is destroyed and rebuilt (that was what made the page flicker)."""
        w = self._home_widgets
        if not w.get("ready"):
            return
        data = home_data(self.app)
        items = self.feed.recent_with_kind()[:6]
        signature = (repr(data["tiles"]), repr(data["system"]), repr(data["ship"]), data["mood"], tuple(items))
        self._update_portrait()
        if signature == self._home_signature:
            return
        self._home_signature = signature
        for (status, sub), (_title, _icon, word, tone, text) in zip(w["tiles"], data["tiles"]):
            status.configure(text="\u25CF  " + word, text_color=STATUS_COLOURS.get(tone, T.TEXT))
            sub.configure(text=text)
        system = data["system"]
        w["system_name"].configure(text=system["name"])
        for key in ("security", "allegiance", "population"):
            w["system_" + key].configure(text=system[key])
        ship = data["ship"]
        shown = ship["name"] if not ship.get("model") or ship["model"].lower() == ship["name"].lower() else "%s  (%s)" % (ship["name"], ship["model"])
        w["ship_name"].configure(text=shown)
        self._update_ship_picture(ship)
        w["where"].configure(text=ship["where"])
        for key in ("fuel", "hull", "shields", "cargo"):
            bar, value = w["bars"][key]
            bar.set(ship[key])
            value.configure(text=ship["cargo_text"] if key == "cargo" else "%d%%" % round(ship[key] * 100))
        if self._mood_score is not None:
            self._mood_score.configure(text=data["mood"])
        self._sync_events(items)

    def _update_ship_picture(self, ship):
        """Her picture of the ship you are flying (see ui/assets/ships/README.txt). Only changes when the ship changes."""
        key = (ship.get("code"), ship.get("model"))
        if key == self._ship_shown or self._ship_label is None:
            return
        self._ship_shown = key
        path = None
        try:
            path = ship_pictures.picture_for(ship.get("code") or "", ship.get("model") or "")
            if path is not None:
                if path not in self._ship_images:
                    from PIL import Image
                    picture = Image.open(path)
                    picture.load()
                    size = portraits.fit(picture.width, picture.height, 290, 100)
                    self._ship_images[path] = self.ctk.CTkImage(light_image=picture, dark_image=picture, size=size)
                self._ship_label.configure(image=self._ship_images[path])
        except Exception:
            log.warning("Could not load the ship picture", exc_info=True)
            path = None
        if path is not None:
            self._ship_outline.grid_remove()
            self._ship_label.grid()
        else:
            self._ship_label.grid_remove()
            self._ship_outline.grid()

    def _sync_events(self, items):
        """The Recent events list: time, kind and words. Rows are re-used."""
        ctk = self.ctk
        while len(self._event_rows) < 6:
            row = len(self._event_rows)
            when = ctk.CTkLabel(self.feed_card, text="", font=self._font(T.SMALL_SIZE + 1), text_color=T.MUTED, anchor="w", width=60)
            when.grid(row=row, column=0, padx=(12, 6), pady=4, sticky="w")
            kind = ctk.CTkLabel(self.feed_card, text="", font=self._font(T.SMALL_SIZE + 1), text_color=T.TEXT, anchor="w", width=130)
            kind.grid(row=row, column=1, padx=6, pady=4, sticky="w")
            text = ctk.CTkLabel(self.feed_card, text="", font=self._font(T.SMALL_SIZE + 1), text_color=T.TEXT, anchor="w",
                                justify="left", wraplength=260)
            text.grid(row=row, column=2, padx=6, pady=4, sticky="w")
            self._autowrap(self.feed_card, text, margin=240, minimum=140)
            self._event_rows.append({"when": when, "kind": kind, "text": text, "shown": None})
        if not items:
            items = [("", "", "Nothing yet. Fly somewhere!", "low")]
        for index, entry in enumerate(self._event_rows):
            if index < len(items):
                when, kind, text, priority = items[index]
                shown = (when, kind, text, priority)
                if entry["shown"] is None:
                    for part in ("when", "kind", "text"):
                        entry[part].grid()
                if entry["shown"] != shown:
                    entry["when"].configure(text=when)
                    entry["kind"].configure(text=("%s   %s" % (T.KIND_ICONS.get(kind, "\u25A4"), kind)) if kind else "")
                    colour = T.BAD if priority == "critical" else (T.MUTED if not kind else T.TEXT)
                    entry["text"].configure(text=text[:160], text_color=colour)
                    entry["shown"] = shown
            elif entry["shown"] is not None:
                for part in ("when", "kind", "text"):
                    entry[part].grid_remove()
                entry["shown"] = None

    # ---- Home page buttons ----
    def clear_events(self):
        self.feed.clear()
        self._home_signature = None
        self._refresh_home()

    def open_system_map(self):
        state = getattr(self.app, "state", None)
        system = getattr(state, "system", None) if state is not None else None
        if not system:
            self.save_note.configure(text="I don't know which system you are in yet.", text_color=T.WARN)
            return
        import urllib.parse
        import webbrowser
        webbrowser.open("https://www.edsm.net/en/system?systemName=" + urllib.parse.quote(system))
        self.save_note.configure(text="Opening %s on EDSM in your browser." % system, text_color=T.MUTED)

    def quick_plot(self):
        self._controls_result(self.app.plot_route_now(""), T.GOOD)

    def quick_map(self):
        self._controls_result(self.app.run_command_now("open the galaxy map", doing="open the galaxy map"), T.WARN)

    def quick_voice(self):
        """Switch her voice on or off (the same setting as the Voice page; press Save settings to keep it)."""
        field = self.model.field("speech.enabled")
        now_on = not bool(self.model.current_value(field))
        self._changed(self.model.set_value(field, now_on))
        switch = getattr(self, "_w_speech_enabled", None)
        if switch is not None:
            (switch.select if now_on else switch.deselect)()
        self.save_note.configure(text="Her voice is now %s. Save settings to keep that." % ("ON" if now_on else "OFF"), text_color=T.WARN)

    def quick_check(self):
        problems = [(label, text) for label, text, tone in collect_status(self.app) if tone in ("bad", "warn")]
        if problems:
            self.save_note.configure(text="Check: " + "; ".join("%s - %s" % p for p in problems)[:140], text_color=T.WARN)
        else:
            self.save_note.configure(text="All systems ready, Commander.", text_color=T.GOOD)

    def quick_journal(self):
        folder = getattr(self.app, "journal_folder", None)
        if not folder:
            self.save_note.configure(text="I can't see the Elite journal folder yet.", text_color=T.WARN)
            return
        try:
            import os
            os.startfile(str(folder))                           # Windows: opens the folder in Explorer
            self.save_note.configure(text="Opening the journal folder.", text_color=T.MUTED)
        except (AttributeError, OSError):
            self.save_note.configure(text="Journal folder: %s" % folder, text_color=T.MUTED)

    def _sync_rows(self, card, pool, data, left_width, left_bold, pad):
        """Make the rows in `card` show `data` [(left, right, right_colour)], touching only what changed."""
        ctk = self.ctk
        while len(pool) < len(data):
            row = len(pool)
            left = ctk.CTkLabel(card, text="", font=self._font(T.SMALL_SIZE if not left_width else None, left_bold),
                                text_color=T.MUTED, anchor="w", width=left_width)
            left.grid(row=row, column=0, padx=(18, 8), pady=pad, sticky="w")
            right = ctk.CTkLabel(card, text="", font=self._font(bold=bool(left_width)), anchor="w", text_color=T.TEXT)
            right.grid(row=row, column=1, padx=8, pady=pad, sticky="w")
            pool.append({"left": left, "right": right, "shown": None})
        for index, (left_text, right_text, colour) in enumerate(data):
            entry = pool[index]
            if entry["shown"] is None:
                entry["left"].grid()
                entry["right"].grid()
            if entry["shown"] != (left_text, right_text, colour):
                entry["left"].configure(text=left_text)
                entry["right"].configure(text=right_text, text_color=colour)
                entry["shown"] = (left_text, right_text, colour)
        for entry in pool[len(data):]:
            if entry["shown"] is not None:
                entry["left"].grid_remove()
                entry["right"].grid_remove()
                entry["shown"] = None

    def _build_page(self, page):
        """One sidebar page: its own content, then any pages merged into it as titled sections."""
        ctk = self.ctk
        frame = ctk.CTkScrollableFrame(self.area, fg_color=T.BG, corner_radius=0)
        frame.grid_columnconfigure(0, weight=1)
        self.page_frames[page.id] = frame
        if page.id in LAZY_PAGES and not any(child.parent == page.id for child in self.model.pages):
            self._prepare_lazy(frame, page)              # a page with 200+ rows: filled in when it is first opened
            return
        row = self._build_section(frame, page, 0, heading=False)
        for child in self.model.pages:
            if child.parent == page.id:
                row = self._build_section(frame, child, row, heading=True)

    def _prepare_lazy(self, frame, page):
        """A long page (What she reacts to, 200+ rows). Only its heading and empty card are made now; the rows are made when you open it,
        a few at a time, so the dashboard window opens straight away (0.96.288)."""
        ctk = self.ctk
        ctk.CTkLabel(frame, text=page.blurb, font=self._font(), text_color=T.MUTED, anchor="w", justify="left",
                     wraplength=720).grid(row=0, column=0, sticky="w", pady=(0, 12))
        card = self._card(frame)
        card.grid(row=1, column=0, sticky="ew")
        card.grid_columnconfigure(0, weight=1)
        note = ctk.CTkLabel(frame, text="Opening the list...", font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w")
        note.grid(row=2, column=0, sticky="w", pady=(8, 0))

        def done():
            try:
                note.destroy()
            except Exception:
                log.debug("ignored error removing the loading note", exc_info=True)

        def build_row(index, field):
            if field.key.startswith("events.modes."):
                try:
                    self._build_light_field(card, index, field)
                    return
                except Exception:
                    log.debug("ignored error: the light row could not be built, using the normal one", exc_info=True)
            self._build_field(card, index, field)          # the presets menu, or if the light row failed

        self._lazy[page.id] = LazyRows(page.fields, build_row, lambda step: self.root.after(DELAY_MS, step), on_done=done)

    def _open_lazy(self, page_id, everything=False):
        """Starts filling a long page (the first time it is shown). everything=True builds every row now (for scrolling to one)."""
        rows = self._lazy.get(page_id)
        if rows is None:
            return
        if everything:
            rows.finish()
        else:
            rows.start()

    def _build_advanced(self, frame, page, fields, row):
        """A collapsed 'Advanced' button under the page's everyday switches: timings, thresholds and things you rarely change."""
        ctk = self.ctk
        card = self._card(frame)
        card.grid_columnconfigure(0, weight=1)
        for index, field in enumerate(fields):
            self._build_field(card, index, field)
        state = {"open": False}
        button = ctk.CTkButton(frame, text="", width=230, anchor="w", font=self._font(), fg_color="transparent", border_width=1, corner_radius=8,
                               border_color=T.BORDER_GLOW, hover_color=T.PANEL_HOVER, text_color=T.MUTED)

        def paint():
            button.configure(text=("\u25BE   Advanced settings (%d)" if state["open"] else "\u25B8   Advanced settings (%d)") % len(fields))
            if state["open"]:
                card.grid(row=row + 1, column=0, sticky="ew", pady=(6, 0))
            else:
                card.grid_forget()

        def toggle(open_=None):
            state["open"] = (not state["open"]) if open_ is None else bool(open_)
            paint()
        button.configure(command=toggle)
        button.grid(row=row, column=0, sticky="w", pady=(12, 0))
        paint()
        self._advanced[page.id] = toggle
        self._advanced_keys[page.id] = {f.key for f in fields}
        return row + 2

    def _build_section(self, frame, page, row, heading):
        """Draws one model page into the frame starting at grid row `row`; returns the next free row."""
        ctk = self.ctk
        if heading:
            ctk.CTkFrame(frame, height=1, fg_color=T.BORDER, corner_radius=0).grid(row=row, column=0, sticky="ew", pady=(28, 10))
            ctk.CTkLabel(frame, text=page.title.upper(), font=self._font(T.BODY_SIZE, True, head=True), text_color=T.ACCENT,
                         anchor="w").grid(row=row + 1, column=0, sticky="w", pady=(0, 4))
            row += 2
        ctk.CTkLabel(frame, text=page.blurb, font=self._font(), text_color=T.MUTED, anchor="w", justify="left",
                     wraplength=720).grid(row=row, column=0, sticky="w", pady=(0, 12))
        row += 1
        if page.id == "overlays":
            try:
                row = self._build_overlay_canvas(frame, row)
            except Exception:
                log.exception("The Overlays picture could not be built (the settings below still work)")
                self._ovl = None
        if page.id == "bookmarks":
            return self._build_bookmarks(frame, page, row)
        if page.id == "setup":
            return self._build_setup(frame, row)
        everyday = [f for f in page.fields if not f.advanced]
        advanced = [f for f in page.fields if f.advanced]
        if everyday:
            card = self._card(frame)
            card.grid(row=row, column=0, sticky="ew")
            card.grid_columnconfigure(0, weight=1)
            row += 1
            for index, field in enumerate(everyday):
                self._build_field(card, index, field)
        if advanced:
            row = self._build_advanced(frame, page, advanced, row)

        extra = []
        if page.id == "voice":
            extra.append(("Test her voice", self.test_voice))
            extra.append(("Prepare her voice now (makes her faster)", self.prepare_voice))
            extra.append(("Run her voice on the graphics card (NVIDIA, downloads about 2.5 GB)", self.install_voice_gpu))
            extra.append(("Go back to the processor voice (deletes that download)", self.remove_voice_gpu))
            extra.append(("Install Australian voice (downloads several GB)", self.install_australian_voice))
            extra.append(("Clear saved voice lines (frees disk space)", self.clear_voice_lines))
        if page.id == "personality":
            extra.append(("Reset her mood", self.reset_mood))
        if page.id == "aichat":
            extra.append(("Install AI chat (downloads the size chosen above: 0.4 to 4.7 GB)", self.install_ai_chat))
            extra.append(("Install AI chat for the graphics card (about 50 MB)", self.install_ai_gpu))
            extra.append(("Test the AI chat", self.test_ai_chat))
        if page.id == "memory":
            extra.append(("Learn from all my old journals", self.learn_from_journals))
        if page.id == "exobiology":
            extra.append(("Show a test biology list for 10 seconds", self.test_bio_overlay))
        if page.id == "listening":
            extra.append(("Refresh microphone list", lambda p=page: self.refresh_mics(p)))
        if page.id == "memory":
            extra += [("What she knows about me (forget one by one)", self.show_knowledge),
                      ("Show what she remembers", self.show_memories),
                      ("Forget everything", self.forget_memories)]
        if page.id == "updates":
            extra += [("Check for updates now", self.check_updates),
                      ("Restart now to install the update", self.restart_to_update),
                      ("Make a file to send when something is wrong", self.make_diagnostics),
                      ("Move Starling to another drive or folder...", self.move_install)]
        if page.id == "navigation":
            extra += [("Plot neutron route to my destination", lambda: self.nav_plot(use_entry=False)),
                      ("Plot the next waypoint in the galaxy map", self.nav_next),
                      ("Clear the route", self.nav_clear),
                      ("Show a test route map for 10 seconds", self.test_route_overlay)]
        if page.id == "hologram":
            extra += [("Move her hologram (drag her, double-click to lock)", self.move_hologram),
                      ("Show her hologram for 10 seconds (test)", self.test_hologram),
                      ("Play all her hologram poses and gestures once (test, about 70 seconds)", self.test_hologram_poses)]
        if page.id == "overlays":
            extra += [("Show her hologram for 10 seconds (test)", self.test_hologram),
                      ("Show a test biology list for 10 seconds", self.test_bio_overlay),
                      ("Show a test route map for 10 seconds", self.test_route_overlay),
                      ("Use my own screenshot as the picture", self.overlay_pick_picture),
                      ("Go back to the drawing", self.overlay_clear_picture)]
        if page.id == "redalert":
            extra += [("Red alert: switch on / off", self.toggle_red_alert),
                      ("Show the RED ALERT banner for 8 seconds (test)", self.test_red_alert)]
        if page.id == "listening":
            extra += [("Learn push-to-talk button", self.learn_button)]
        if page.id == "developer":
            extra += [("Test her voice", self.test_voice),
                      ("Test the honk now", self.test_honk),
                      ("Look for my joystick / HOTAS", self.scan_joysticks),
                      ("Record my buttons", self.record_buttons),
                      ("Copy my log to the clipboard (to send to Claude)", self.copy_log),
                      ("Make a file to send when something is wrong", self.make_diagnostics)]
        if page.id == "voice":
            self._build_voice_progress(frame, row)
            row += 1
        for text, command in extra:
            ctk.CTkButton(frame, text=text, width=230, font=self._font(), fg_color=T.PANEL, border_width=1, corner_radius=8,
                          border_color=T.ACCENT_DIM, hover_color=T.PANEL_HOVER, text_color=T.TEXT, command=command).grid(
                row=row, column=0, sticky="w", pady=(12, 0))
            row += 1
        if page.id == "developer":
            self._build_try_box(frame, row)
            row += 1
        if page.id == "keybinds":
            row = self._build_key_check(frame, row)
        if page.id == "navigation":
            line = ctk.CTkFrame(frame, fg_color=T.BG, corner_radius=0)
            line.grid(row=row, column=0, sticky="ew", pady=(16, 0))
            line.grid_columnconfigure(0, weight=1)
            self.nav_entry = ctk.CTkEntry(line, font=self._font(), fg_color=T.PANEL, border_color=T.BORDER, text_color=T.TEXT,
                                          placeholder_text="Or type any system here, e.g. Colonia", corner_radius=8)
            self.nav_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
            ctk.CTkButton(line, text="Plot to this system", width=170, font=self._font(), fg_color=T.PANEL, border_width=1,
                          corner_radius=8, border_color=T.ACCENT_DIM, hover_color=T.PANEL_HOVER, text_color=T.TEXT,
                          command=lambda: self.nav_plot(use_entry=True)).grid(row=0, column=1)
            ctk.CTkLabel(frame, text="Plotting a route needs you to be in the game (so she knows where you are). "
                                     "'Plot the next waypoint' waits 4 seconds so you can click back into Elite first.",
                         font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w", justify="left",
                         wraplength=720).grid(row=row + 1, column=0, sticky="w", pady=(8, 0))
            row += 2
        if page.id == "streaming":
            row = self._build_streaming(frame, row)
        return row

    # ---- the Streaming page: status, what happened lately, and a test box ----
    def _build_streaming(self, frame, row):
        ctk = self.ctk
        self.stream_status = ctk.CTkLabel(frame, text="", font=self._font(T.BODY_SIZE, True), text_color=T.MUTED, anchor="w", justify="left", wraplength=720)
        self.stream_status.grid(row=row, column=0, sticky="w", pady=(16, 4))
        self.stream_log = ctk.CTkLabel(frame, text="Nothing from chat yet.", font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w",
                                       justify="left", wraplength=720)
        self.stream_log.grid(row=row + 1, column=0, sticky="w")
        line = ctk.CTkFrame(frame, fg_color=T.BG, corner_radius=0)
        line.grid(row=row + 2, column=0, sticky="ew", pady=(14, 0))
        line.grid_columnconfigure(0, weight=1)
        self.stream_entry = ctk.CTkEntry(line, font=self._font(), fg_color=T.PANEL, border_color=T.BORDER, text_color=T.TEXT,
                                         placeholder_text="Test: type what a viewer would, e.g. !lights or !starling what is a neutron star?", corner_radius=8)
        self.stream_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ctk.CTkButton(line, text="Send as a viewer", width=150, font=self._font(), fg_color=T.PANEL, border_width=1, corner_radius=8,
                      border_color=T.ACCENT_DIM, hover_color=T.PANEL_HOVER, text_color=T.TEXT,
                      command=lambda: self.stream_test(False)).grid(row=0, column=1, padx=(0, 6))
        ctk.CTkButton(line, text="Send as me", width=110, font=self._font(), fg_color=T.PANEL, border_width=1, corner_radius=8,
                      border_color=T.ACCENT_DIM, hover_color=T.PANEL_HOVER, text_color=T.TEXT,
                      command=lambda: self.stream_test(True)).grid(row=0, column=2)
        ctk.CTkLabel(frame, text="The test goes through the same rules as real chat (cooldowns, who may use it, what is switched on), even when chat is off. "
                                 "Ship actions only work while you are in the game, in your ship.",
                     font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w", justify="left",
                     wraplength=720).grid(row=row + 3, column=0, sticky="w", pady=(8, 0))
        self._refresh_streaming()
        return row + 4

    def _refresh_streaming(self):
        bridge = getattr(self.app, "stream_chat", None)
        if getattr(self, "stream_status", None) is None:
            return
        if bridge is None:
            self.stream_status.configure(text="Chat is not available (see the log).", text_color=T.BAD)
            return
        text = bridge.status()
        colour = T.GOOD if "Connected" in text and "Can't" not in text else (T.MUTED if text.startswith(("Off", "Chat is on")) else T.WARN)
        login = str(getattr(bridge, "login_text", "") or "")
        self.stream_status.configure(text="Status: " + text + ("\n" + login if login else ""), text_color=colour)
        lines = bridge.recent(8)
        self.stream_log.configure(text="\n".join(lines) if lines else "Nothing from chat yet.")

    def stream_test(self, as_streamer):
        bridge = getattr(self.app, "stream_chat", None)
        text = self.stream_entry.get().strip() if getattr(self, "stream_entry", None) is not None else ""
        if bridge is None:
            self._controls_result("Chat is not available (see the log).", T.BAD)
            return
        if not text:
            self._controls_result("Type a pretend chat message in the box first.", T.WARN)
            return
        if self.model.dirty():
            self.model.save()
        words = {"done": "Done.", "answered": "She answered.", "ignored": "Ignored: it didn't start with the chat word or a ! command from the list.",
                 "blocked": "Blocked", "cooldown": "Too soon (cooldown)", "refused": "Refused", "failed": "She couldn't do that"}

        def finished(result):
            note = ("%s (%s)." % (words.get(result.status, result.status), result.note)) if result.note and result.status in ("blocked", "cooldown", "refused", "failed") \
                else words.get(result.status, result.status)
            self.root.after(0, lambda: self._controls_result(note, T.GOOD if result.status in ("done", "answered") else T.WARN))
        bridge.pretend("Streamer" if as_streamer else "TestViewer", text, owner=as_streamer, done=finished)

    # ---- the Get started checklist (what is on it lives in ui/setup_check.py) ----
    SETUP_COLOURS = {"ok": T.GOOD, "wait": T.WARN, "todo": T.WARN, "bad": T.BAD, "optional": T.MUTED}
    SETUP_MARKS = {"ok": "\u2714", "wait": "\u25CC", "todo": "\u25CF", "bad": "\u2716", "optional": "\u25CB"}

    def _build_setup(self, frame, row):
        ctk = self.ctk
        self._setup_keys = None                                   # the last key check: (working, missing, clashes)
        self._setup_shown = None
        self.setup_headline = ctk.CTkLabel(frame, text="", font=self._font(T.BODY_SIZE + 1, True, head=True), text_color=T.ACCENT,
                                           anchor="w", justify="left", wraplength=720)
        self.setup_headline.grid(row=row, column=0, sticky="w", pady=(0, 8))
        self.setup_holder = ctk.CTkFrame(frame, fg_color=T.BG, corner_radius=0)
        self.setup_holder.grid(row=row + 1, column=0, sticky="ew")
        self.setup_holder.grid_columnconfigure(0, weight=1)
        bar = ctk.CTkFrame(frame, fg_color=T.BG, corner_radius=0)
        bar.grid(row=row + 2, column=0, sticky="w", pady=(14, 0))
        ctk.CTkButton(bar, text="Check again", width=140, font=self._font(), fg_color=T.PANEL, border_width=1, corner_radius=8,
                      border_color=T.ACCENT_DIM, hover_color=T.PANEL_HOVER, text_color=T.TEXT,
                      command=lambda: self._refresh_setup(force=True)).grid(row=0, column=0, padx=(0, 10))
        ctk.CTkButton(bar, text="I'm done - go to Home", width=190, font=self._font(), fg_color=T.PANEL, border_width=1, corner_radius=8,
                      border_color=T.ACCENT, hover_color=T.PANEL_HOVER, text_color=T.ACCENT,
                      command=self.finish_setup).grid(row=0, column=1)
        self.setup_result = ctk.CTkLabel(frame, text="", font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w",
                                         justify="left", wraplength=720)
        self.setup_result.grid(row=row + 3, column=0, sticky="w", pady=(10, 0))
        ctk.CTkLabel(frame, text="You can open this page again any time from the menu on the left.", font=self._font(T.SMALL_SIZE),
                     text_color=T.MUTED, anchor="w").grid(row=row + 4, column=0, sticky="w", pady=(6, 0))
        return row + 5

    def _refresh_setup(self, force=False):
        """Redraws the checklist, but only when something on it changed (so the window stays calm)."""
        holder = getattr(self, "setup_holder", None)
        if holder is None:
            return
        try:
            items = setup_check.setup_items(self.app, getattr(self, "_setup_keys", None))
        except Exception:
            log.exception("The Get started checklist failed")
            return
        signature = tuple((i["id"], i["state"], i["text"]) for i in items)
        if not force and signature == getattr(self, "_setup_shown", None):
            return
        self._setup_shown = signature
        ctk = self.ctk
        for child in holder.winfo_children():
            child.destroy()
        self.setup_headline.configure(text=setup_check.headline(items))
        for index, item in enumerate(items):
            colour = self.SETUP_COLOURS.get(item["state"], T.MUTED)
            card = self._card(holder)
            card.grid(row=index, column=0, sticky="ew", pady=(0, 8))
            card.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(card, text=self.SETUP_MARKS.get(item["state"], "\u25CB"), font=self._font(T.TITLE_SIZE, True), text_color=colour,
                         width=40).grid(row=0, column=0, rowspan=2, padx=(10, 4), pady=10)
            ctk.CTkLabel(card, text=item["title"], font=self._font(T.BODY_SIZE, True, head=True), text_color=T.TEXT,
                         anchor="w").grid(row=0, column=1, sticky="w", pady=(10, 0))
            ctk.CTkLabel(card, text=item["text"], font=self._font(T.SMALL_SIZE + 1), text_color=T.MUTED, anchor="w", justify="left",
                         wraplength=480).grid(row=1, column=1, sticky="w", pady=(2, 10), padx=(0, 10))
            if item["action"]:
                words, action = item["action"]
                ctk.CTkButton(card, text=words, width=200, font=self._font(), fg_color=T.PANEL, border_width=1, corner_radius=8,
                              border_color=colour, hover_color=T.PANEL_HOVER, text_color=T.TEXT,
                              command=lambda a=action: self._setup_action(a)).grid(row=0, column=2, rowspan=2, padx=(0, 12), pady=10)

    def _setup_action(self, action):
        """One button on the checklist."""
        try:
            if action.startswith("page:"):
                page_id = action[5:]
                page_id = SECTION_OF.get(page_id, page_id)       # 'listening' is a section of the Voice page, not a page of its own
                self.show(page_id if page_id in self.page_frames else "home")
            elif action == "test_voice":
                self.test_voice()
            elif action == "prepare_voice":
                self.prepare_voice()
            elif action == "listen_on":
                self._setup_set("stt.enabled", True, "Listening is on. Close Starling and open it again, and she will start listening.")
            elif action == "listen_balanced":
                self._setup_set("stt.model", setup_check.BETTER_MODEL,
                                "Saved. Close Starling and open it again; she downloads the better listening model once.")
            elif action == "check_keys":
                self._setup_check_keys()
            elif action == "train_voice":
                self._setup_train_voice()
        except Exception:
            log.exception("A Get started button failed: %s", action)
            self._controls_result("That didn't work. Open the Developer page and copy the log to send to Claude.", T.BAD, target="setup_result")

    def _setup_set(self, key, value, message):
        field = self.model.field(key)
        self._changed(self.model.set_value(field, value))
        ok, why = self.model.save()
        self._controls_result(message if ok else why, T.GOOD if ok else T.BAD, target="setup_result")
        self.root.after(120, lambda: self._refresh_setup(force=True))      # not inside the button's own click (it gets rebuilt)

    def _setup_train_voice(self):
        runner = self.app.ensure_commands()
        trainer = getattr(self.app, "trainer", None)
        if runner is None or trainer is None:
            self._controls_result("Voice training could not start. Check the log.", T.BAD, target="setup_result")
            return
        if not trainer.start_session():
            self._controls_result("I have no training phrases to use. Check the log.", T.BAD, target="setup_result")
            return
        self._controls_result("Training started. Say each phrase when she asks. Say 'stop' to end it.", T.GOOD, target="setup_result")

    def _setup_check_keys(self):
        runner = self.app.ensure_commands()
        if runner is None:
            self._controls_result("Voice commands could not start. Check the log.", T.BAD, target="setup_result")
            return
        working, problems = runner.binding_report()
        clashes = runner.binding_conflicts()
        self._setup_keys = (working, len(problems), len(clashes))
        self._controls_result("Key check done. The full list is on the Keybinds page (press Check my Elite keys there).", T.MUTED,
                              target="setup_result")
        self.root.after(120, lambda: self._refresh_setup(force=True))

    def finish_setup(self):
        self.app.settings.set("app.first_run_done", True)
        try:
            self.app.settings.save()
        except Exception:
            log.exception("Could not remember that the checklist is done")
        self.show("home")

    def _build_bookmarks(self, frame, page, row=1):
        """Eleven boxes in two columns: Home and Bookmark 1-10. Each holds a system name."""
        ctk = self.ctk
        grid = ctk.CTkFrame(frame, fg_color=T.BG, corner_radius=0)
        grid.grid(row=row, column=0, sticky="ew")
        grid.grid_columnconfigure((0, 1), weight=1, uniform="bm")
        self._bookmark_entries = {}
        self._bookmark_seen = {}
        for index, field in enumerate(page.fields):
            card = self._card(grid)
            card.grid(row=index // 2, column=index % 2, sticky="ew", padx=(0 if index % 2 == 0 else 8, 8 if index % 2 == 0 else 0), pady=6)
            card.grid_columnconfigure(0, weight=1)
            is_home = field.key == "bookmarks.home"
            title = ctk.CTkLabel(card, text=("\u25C8  " if is_home else "\u25C6  ") + field.label.upper(),
                                 font=self._font(T.BODY_SIZE, True, head=True),
                                 text_color=T.ORANGE if is_home else T.ACCENT, anchor="w")
            title.grid(row=0, column=0, columnspan=2, padx=16, pady=(12, 4), sticky="w")
            entry = ctk.CTkEntry(card, font=self._font(), fg_color=T.BG, border_color=T.BORDER, text_color=T.TEXT,
                                 placeholder_text=field.placeholder, corner_radius=8)
            current = self.model.current_value(field)
            if current:
                entry.insert(0, str(current))
            commit = lambda _e=None, f=field, w=entry: self._changed(self.model.set_value(f, w.get()))
            entry.bind("<Return>", commit)
            entry.bind("<FocusOut>", commit)
            entry.grid(row=1, column=0, padx=(16, 6), pady=(0, 12), sticky="ew")
            ctk.CTkButton(card, text="Here", width=58, font=self._font(T.SMALL_SIZE), fg_color=T.PANEL, border_width=1,
                          border_color=T.ACCENT_DIM, hover_color=T.PANEL_HOVER, text_color=T.TEXT, corner_radius=8,
                          command=lambda f=field, w=entry: self.use_current_system(f, w)).grid(row=1, column=1, padx=(0, 16), pady=(0, 12))
            self._bookmark_entries[field.key] = (field, entry)
            self._bookmark_seen[field.key] = str(current or "")
        ctk.CTkLabel(frame, text="'Here' fills the box with the system you are in now. You can also say: \"Starling, save this system as bookmark 3\".",
                     font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w", justify="left", wraplength=720).grid(
            row=row + 1, column=0, sticky="w", pady=(10, 0))
        return row + 2

    def use_current_system(self, field, entry):
        state = getattr(self.app, "state", None)
        system = getattr(state, "system", None) if state is not None else None
        if not system:
            self.save_note.configure(text="I don't know which system you are in yet. Make a jump first.", text_color=T.WARN)
            return
        entry.delete(0, "end")
        entry.insert(0, system)
        self._changed(self.model.set_value(field, system))
        self.save_note.configure(text="%s set to %s. Save settings to keep it." % (field.label, system), text_color=T.GOOD)

    def _sync_bookmarks(self):
        """A bookmark saved by voice shows up here. A box is only rewritten when the SETTING changed behind your back,
        never because of what you are typing (the old version compared with the box itself and wiped your typing)."""
        entries = getattr(self, "_bookmark_entries", None) or {}
        seen = self._bookmark_seen
        for key, (field, entry) in entries.items():
            wanted = str(self.model.current_value(field) or "")
            if seen.get(key) == wanted:
                continue
            seen[key] = wanted
            if entry.get() != wanted:
                entry.delete(0, "end")
                entry.insert(0, wanted)

    LIGHT_MODE_TEXT = {"speak": "She speaks", "quiet": "Quiet", "ignore": "Ignored"}

    def _build_light_field(self, card, row, field):
        """One 'What she reacts to' row made of plain tkinter widgets (0.96.288 still took 30 to 40 seconds to open this page on a Ryzen 7 2700,
        because each fancy customtkinter piece costs about 25 milliseconds and there are 200+ rows). A plain widget costs about 1 millisecond.
        The choice is a button: click it to go She speaks > Quiet > Ignored > She speaks. Same settings, same saving."""
        import tkinter as tk
        left = tk.Frame(card, bg=T.PANEL)
        left.grid(row=row, column=0, sticky="w", padx=18, pady=7)
        tk.Label(left, text=field.label, font=self._font(bold=True), fg=T.TEXT, bg=T.PANEL, anchor="w").pack(anchor="w")
        note = field.help.strip()
        if note:
            help_label = tk.Label(left, text=note, font=self._font(T.SMALL_SIZE), fg=T.MUTED, bg=T.PANEL, anchor="w", justify="left", wraplength=560)
            help_label.pack(anchor="w")
            helps = getattr(card, "_starling_helps", None)
            if helps is None:
                helps = card._starling_helps = []
                card.bind("<Configure>", lambda e, h=helps: self._rewrap(h, e.width), add="+")
            helps.append(help_label)
        labels = self.model.labels(field)
        values = [value for _label, value in self.model.choices(field)]

        def value_now():
            return self.model.current_value(field) or "speak"

        button = tk.Button(card, text="", width=12, relief="flat", bd=0, cursor="hand2", font=self._font(bold=True), bg=T.BG, activebackground=T.PANEL_HOVER)

        def paint():
            value = value_now()
            colour = {"speak": T.ACCENT, "quiet": T.WARN}.get(value, T.MUTED)
            button.configure(text=self.LIGHT_MODE_TEXT.get(value, str(value)), fg=colour, activeforeground=colour)

        def cycle():
            current = value_now()
            index = values.index(current) if current in values else 0
            self._changed(self.model.set_choice(field, labels[(index + 1) % len(labels)]))
            paint()

        button.configure(command=cycle)
        paint()
        button.grid(row=row, column=1, padx=18, pady=7, sticky="e")
        setattr(self, "_w_" + field.key.replace(".", "_"), button)

    @staticmethod
    def _rewrap(labels, card_width):
        """Sets the wrap width of a card's explanation labels, only when it really changed."""
        try:
            wrap = max(240, int(card_width) - 340)
        except (TypeError, ValueError):
            return
        for label in labels:
            if getattr(label, "_starling_wrap", None) != wrap:
                label._starling_wrap = wrap
                label.configure(wraplength=wrap)

    def _build_field(self, card, row, field):
        ctk = self.ctk
        left = ctk.CTkFrame(card, fg_color="transparent")
        left.grid(row=row, column=0, sticky="w", padx=18, pady=9)
        title = ctk.CTkFrame(left, fg_color="transparent")
        title.pack(anchor="w")
        ctk.CTkLabel(title, text=field.label, font=self._font(bold=True), text_color=T.TEXT, anchor="w").pack(side="left")
        if field.new:
            ctk.CTkLabel(title, text=" NEW ", font=self._font(T.SMALL_SIZE - 2, True), text_color=T.BG, fg_color=T.ORANGE, corner_radius=4).pack(side="left", padx=(8, 0))
        note = field.help + ("  (applies after restart)" if field.restart else "")
        if note.strip():
            help_label = ctk.CTkLabel(left, text=note.strip(), font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w", justify="left", wraplength=560)
            help_label.pack(anchor="w")
            # the explanation wraps to the room there is (the switch or menu on the right takes about 340 pixels), instead of being cut off.
            # One resize watcher per card (it used to be one per row, which made a 200-row page crawl) and a label is only touched when its width changes.
            helps = getattr(card, "_starling_helps", None)
            if helps is None:
                helps = card._starling_helps = []
                card.bind("<Configure>", lambda e, h=helps: self._rewrap(h, e.width), add="+")
            helps.append(help_label)

        if field.kind == "choice":
            menu = ctk.CTkOptionMenu(card, values=self.model.labels(field), width=260, font=self._font(),
                                     fg_color=T.BG, button_color=T.BORDER, button_hover_color=T.ACCENT,
                                     dropdown_fg_color=T.PANEL, dropdown_hover_color=T.PANEL_HOVER,
                                     dropdown_text_color=T.TEXT, text_color=T.TEXT,
                                     command=lambda label, f=field: self._changed(self.model.set_choice(f, label)))
            menu.set(self.model.current_label(field))
            menu.grid(row=row, column=1, padx=18, pady=9, sticky="e")
            field_widget = menu
        elif field.kind == "toggle":
            switch = ctk.CTkSwitch(card, text="", progress_color=T.ACCENT, button_color=T.TEXT, fg_color=T.BORDER,
                                   command=lambda: None)
            switch.configure(command=lambda f=field, s=switch: self._changed(self.model.set_value(f, bool(s.get()))))
            if self.model.current_value(field):
                switch.select()
            switch.grid(row=row, column=1, padx=18, pady=9, sticky="e")
            field_widget = switch
        else:
            entry = ctk.CTkEntry(card, width=260, font=self._font(), fg_color=T.BG, border_color=T.BORDER,
                                 text_color=T.TEXT, placeholder_text=field.placeholder)
            current = self.model.current_value(field)
            if current:
                entry.insert(0, str(current))
            commit = lambda _e=None, f=field, w=entry: self._changed(self.model.set_value(f, w.get()))
            entry.bind("<Return>", commit)
            entry.bind("<FocusOut>", commit)
            entry.grid(row=row, column=1, padx=18, pady=9, sticky="e")
            field_widget = entry
        setattr(self, "_w_" + field.key.replace(".", "_"), field_widget)

        if row:
            pass

    def _build_try_box(self, frame, row):
        ctk = self.ctk
        box = self._card(frame)
        box.grid(row=row, column=0, sticky="ew", pady=(16, 0))
        box.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(box, text="Try a command (nothing is pressed)", font=self._font(bold=True), text_color=T.ACCENT,
                     anchor="w").grid(row=0, column=0, padx=18, pady=(12, 0), sticky="w")
        self.try_entry = ctk.CTkEntry(box, font=self._font(), fg_color=T.BG, border_color=T.BORDER, text_color=T.TEXT,
                                      placeholder_text="e.g. could you please put the wheels down")
        self.try_entry.grid(row=1, column=0, padx=18, pady=8, sticky="ew")
        self.try_entry.bind("<Return>", lambda _e: self.try_command())
        ctk.CTkButton(box, text="Try", width=80, font=self._font(), fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER,
                      text_color=T.BG, command=self.try_command).grid(row=1, column=1, padx=(0, 18), pady=8)
        self.try_result = ctk.CTkLabel(box, text="", font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w",
                                       justify="left", wraplength=560)
        self.try_result.grid(row=2, column=0, columnspan=2, padx=18, pady=(0, 12), sticky="w")

    # ------------------------------------------------------------------ actions
    def _controls_result(self, text, colour=None, target="try_result"):
        label = getattr(self, target, None)
        if label is not None:
            try:
                label.configure(text=text, text_color=colour or T.MUTED)
            except Exception:                                  # the page that owned the label was rebuilt
                pass
        self.save_note.configure(text=text.splitlines()[0][:110] if text else "", text_color=colour or T.MUTED)

    def try_command(self):
        runner = self.app.ensure_commands()
        if runner is None:
            self._controls_result("Voice commands could not start. Check the log.", T.BAD)
            return
        lines = runner.explain(self.try_entry.get())
        self._controls_result("\n".join(lines), T.TEXT)

    def _build_key_check(self, frame, row):
        """The key check on the Keybinds page: a button and the report. She only lists; she never changes your keys."""
        ctk = self.ctk
        ctk.CTkButton(frame, text="Check my Elite keys", width=230, font=self._font(), fg_color=T.PANEL, border_width=1,
                      corner_radius=8, border_color=T.ACCENT_DIM, hover_color=T.PANEL_HOVER, text_color=T.TEXT,
                      command=self.check_keys).grid(row=row, column=0, sticky="w", pady=(16, 0))
        self.key_result = ctk.CTkLabel(frame, text="", font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w",
                                       justify="left", wraplength=720)
        self.key_result.grid(row=row + 1, column=0, sticky="w", pady=(10, 0))
        return row + 2

    def check_keys(self):
        runner = self.app.ensure_commands()
        if runner is None:
            self._controls_result("Voice commands could not start. Check the log.", T.BAD, target="key_result")
            return
        working, problems = runner.binding_report()
        path = runner.book.path
        head = "%d commands have a keyboard key%s." % (working, " (from %s)" % path.name if path else "")
        used = getattr(runner.book, "overlays", None) or {}
        if used:
            head += "\nKeys read from other presets: " + ", ".join("%s = %s" % (g, p.name) for g, p in used.items()) + "."
        else:
            head += "\nEvery group of controls is read from the same file. If one of them uses another preset, type its name on the Keybinds page."
        try:
            from control import binds as _binds
            head += "\n" + "\n".join(_binds.describe_folder(runner.book.folder))
        except Exception:
            pass
        try:
            import time as _time
            if path:
                head += "\nThat file was last saved by Elite at %s. If you changed keys just now, press APPLY in Elite's controls screen, then check again." % \
                    _time.strftime("%H:%M on %d %b", _time.localtime(path.stat().st_mtime))
        except OSError:
            pass
        if problems:
            head += "\n\nMissing keybinds (each needs a KEYBOARD key, a chord like [T]+[B] is fine). Set them yourself in Elite: Options > Controls. I never change your keys:\n- " + "\n- ".join(
                "%s" % why for _label, why in problems)
        clashes = runner.binding_conflicts()
        if clashes:
            head += "\n\nKeys that clash (Elite may do the wrong thing):\n- " + "\n- ".join(clashes)
        else:
            head += "\nNo key clashes found."
        try:
            from core.logger import get_logger
            get_logger("controls").info("Key check:\n%s", head)         # the whole report, in case the box is too small to show it
        except Exception:
            pass
        self._controls_result(head, T.GOOD if not (problems or clashes) else T.WARN, target="key_result")

    def scan_joysticks(self):
        reader = self.app.ensure_buttons()
        if reader is None:
            self._controls_result("Joystick reading only works on Windows.", T.WARN)
            return
        devices = reader.devices(force=True)
        if not devices:
            self._controls_result("No joystick found. Plug it in, then press this again.", T.WARN)
            return
        names = ", ".join(("%s [HOTAS]" if d.is_hotas() else "%s") % d.name for d in devices)
        self._controls_result("Found: " + names, T.GOOD)

    def _poll_ui_requests(self):
        """Her voice can ask for a window ('show the memory window', 'close the memory window'); this answers it, twice a second."""
        try:
            requests = getattr(self.app, "ui_requests", None)
            while requests:
                name = requests.pop(0)
                if name == "memory_window":
                    self.show_knowledge()
                elif name == "hologram_test":
                    if getattr(self, "hologram_window", None) is not None:
                        self.hologram_window.show_test(8)
                elif name == "memory_window_close":
                    if getattr(self, "knowledge_window", None) is not None:
                        self.knowledge_window.close()
        except Exception:
            log.exception("A window request from her voice failed")
        try:
            self.root.after(500, self._poll_ui_requests)
        except Exception:
            pass

    def show_knowledge(self):
        """Opens the 'What she knows about you' window (ui/knowledge_window.py): every kept fact with its own Forget button."""
        try:
            if getattr(self, "knowledge_window", None) is None:
                from ui.knowledge_window import KnowledgeWindow
                self.knowledge_window = KnowledgeWindow(self)
            self.knowledge_window.open()
        except Exception:
            log.exception("The knowledge window could not open")
            self._controls_result("That window could not open (details are in the log).", T.WARN)

    def show_memories(self):
        self._controls_result(self.app.memory_text(), T.GOOD)

    def learn_from_journals(self):
        """Starts the one-off read of every old journal file, then keeps the screen note up to date until it is done."""
        try:
            scan = self.app.ensure_history_scan()
            self._controls_result(scan.start(), T.GOOD)
            self._poll_history(scan)
        except Exception:
            log.exception("The journal reader could not start")
            self._controls_result("The journal reader could not start (details are in the log).", T.WARN)

    def _poll_history(self, scan):
        self._controls_result(scan.status(), T.GOOD if not scan.running else T.WARN)
        if scan.running:
            self.root.after(1500, lambda: self._poll_history(scan))
        else:
            try:
                from navigation.voice import Narrator
                Narrator(lambda: self.app.speech, lambda: self.app.dialogue, self.app.settings).say(
                    "HistoryLearned", {"Species": scan.summary.get("species_total", 0), "Journals": scan.summary.get("journals", 0)})
            except Exception:
                log.exception("Could not say that the journals were read")

    def forget_memories(self):
        from tkinter import messagebox
        if not messagebox.askyesno("Forget everything", "Delete ALL of her memories and the hours-together count? This cannot be undone."):
            return
        self._controls_result(self.app.forget_memories(), T.WARN)

    def copy_log(self):
        """Puts the end of logs/starling.log on the clipboard, so you can paste it into a chat when something is not working."""
        from core import paths
        try:
            lines = (paths.LOGS_DIR / "starling.log").read_text(encoding="utf-8", errors="replace").splitlines()[-300:]
            text = "\n".join(lines)
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.save_note.configure(text="Copied the last %d log lines. Paste them into the chat." % len(lines), text_color=T.GOOD)
        except OSError:
            self.save_note.configure(text="I could not find the log file yet.", text_color=T.WARN)

    def make_diagnostics(self):
        """Makes a zip of the logs and settings (secrets removed) on the desktop and opens the folder, to send to whoever is helping."""
        import os
        from pathlib import Path
        from core import diagnostics, paths
        from core.app import APP_VERSION
        try:
            desktop = Path.home() / "Desktop"
            target = desktop if desktop.is_dir() else paths.DATA_DIR
            out = diagnostics.make_bundle(paths.SETTINGS_FILE, paths.LOGS_DIR, paths.DATA_DIR, APP_VERSION, target,
                                          commander=getattr(getattr(self.app, "state", None), "commander", None))
            self._controls_result("Made %s (keys and tokens are removed). Send that file." % out.name, T.GOOD)
            try:
                os.startfile(str(out.parent))                    # Windows: opens the folder
            except (AttributeError, OSError):
                pass
        except Exception as error:
            self._controls_result("I couldn't make the file: %s" % error, T.WARN)

    def install_ai_chat(self):
        """Personality page: download the AI chat engine and model in the background and show the progress."""
        import threading
        if getattr(self, "_ai_busy", False):
            self._controls_result("The AI chat is already being installed. Please wait.", T.WARN)
            return
        self._ai_busy = True
        say = lambda text, colour=None: self.root.after(0, lambda: self._controls_result(text, colour))
        say("Installing the AI chat. This can take a few minutes. You can keep using Starling.", T.WARN)

        def work():
            try:
                ok, message = self.app.install_ai_chat(progress=lambda text: say(str(text).strip(), T.WARN))
            except Exception as exc:
                ok, message = False, "The install failed: %s" % exc
            finally:
                self._ai_busy = False
            say(message + ("" if ok else " Nothing else is affected."), T.GOOD if ok else T.BAD)
        threading.Thread(target=work, name="install-ai-chat", daemon=True).start()

    def install_voice_gpu(self):
        """Voice page: download the graphics-card voice library in the background and show the progress."""
        import threading
        if getattr(self, "_gpu_voice_busy", False):
            self._controls_result("That is already being installed. Please wait.", T.WARN)
            return
        self._gpu_voice_busy = True
        say = lambda text, colour=None: self.root.after(0, lambda: self._controls_result(text, colour))
        say("Installing the graphics-card voice library. It is about 2.5 GB, so give it a few minutes. You can keep using Starling.", T.WARN)

        def work():
            try:
                ok, message = self.app.install_voice_gpu(progress=lambda text: say(str(text).strip(), T.WARN))
            except Exception as exc:
                ok, message = False, "The install failed: %s" % exc
            finally:
                self._gpu_voice_busy = False
            say(message, T.GOOD if ok else T.BAD)
        threading.Thread(target=work, name="install-voice-gpu", daemon=True).start()

    def remove_voice_gpu(self):
        from tkinter import messagebox
        if messagebox.askyesno("Processor voice", "Delete the graphics-card voice download (about 2.5 GB)? Her voice goes back to the processor after a restart."):
            self._controls_result(self.app.remove_voice_gpu(), T.GOOD)

    def install_ai_gpu(self):
        """Personality page: download the graphics-card AI engine in the background and show the progress."""
        import threading
        if getattr(self, "_ai_busy", False):
            self._controls_result("The AI chat is already being installed. Please wait.", T.WARN)
            return
        self._ai_busy = True
        say = lambda text, colour=None: self.root.after(0, lambda: self._controls_result(text, colour))
        say("Installing the graphics-card engine for the AI chat. You can keep using Starling.", T.WARN)

        def work():
            try:
                ok, message = self.app.install_ai_gpu(progress=lambda text: say(str(text).strip(), T.WARN))
            except Exception as exc:
                ok, message = False, "The install failed: %s" % exc
            finally:
                self._ai_busy = False
            say(message + ("" if ok else " Nothing else is affected."), T.GOOD if ok else T.BAD)
        threading.Thread(target=work, name="install-ai-gpu", daemon=True).start()

    def clear_voice_lines(self):
        """Voice page: delete the saved voice lines to free disk space (safe: they are made again when needed)."""
        from tkinter import messagebox
        from tts import voice_space
        size = voice_space.gb(voice_space.cache_bytes())
        if not messagebox.askyesno("Clear saved voice lines", "Delete her saved voice lines (%s)? Her memory and settings are not touched. "
                                   "Lines are made again when she needs them, a little slower at first." % size):
            return
        self._controls_result(self.app.clear_voice_lines(), T.GOOD)

    def install_australian_voice(self):
        """Voice page: install the optional Australian voice (MeloTTS) in the background, in its own private folder."""
        import threading
        if getattr(self, "_aus_busy", False):
            self._controls_result("The Australian voice is already being installed. Please wait.", T.WARN)
            return
        self._aus_busy = True
        say = lambda text, colour=None: self.root.after(0, lambda: self._controls_result(text, colour))
        say("Installing the Australian voice. It downloads several GB and can take 10-20 minutes. You can keep using Starling.", T.WARN)

        def work():
            try:
                ok, message = self.app.install_australian_voice(progress=lambda text: say(str(text).strip(), T.WARN))
            except Exception as exc:
                ok, message = False, "The install failed: %s" % exc
            finally:
                self._aus_busy = False
            say(message + ("" if ok else " Nothing else is affected."), T.GOOD if ok else T.BAD)
        threading.Thread(target=work, name="install-australian-voice", daemon=True).start()

    def test_ai_chat(self):
        """Personality page: start the AI chat and ask it for one sentence."""
        import threading
        say = lambda text, colour=None: self.root.after(0, lambda: self._controls_result(text, colour))
        say("Testing the AI chat. The first time it has to load the model, so give it a few seconds...", T.WARN)

        def work():
            try:
                ok, message = self.app.test_ai_chat()
            except Exception as exc:
                ok, message = False, "The test failed: %s" % exc
            say(message, T.GOOD if ok else T.BAD)
        threading.Thread(target=work, name="test-ai-chat", daemon=True).start()

    def check_updates(self):
        """Updates page: look on GitHub (in the background) and say what was found."""
        import threading
        service = self.app.ensure_updates()
        self._controls_result("Checking GitHub...", T.WARN)

        def work():
            text = service.check()
            self.root.after(0, lambda: self._controls_result(text, T.GOOD))
        threading.Thread(target=work, name="update-now", daemon=True).start()

    def restart_to_update(self):
        """Updates page: close and reopen through Starling.exe, which installs the downloaded version."""
        ok, text = self.app.ensure_updates().restart_now()
        self._controls_result(text, T.GOOD if ok else T.WARN)
        if ok:
            self.root.after(800, self.close)

    def move_install(self):
        """Updates page: move the whole Starling install (for example from the C drive to the D drive). She closes, a small window
        copies everything and checks it, switches over, deletes the old copy and opens Starling.exe again."""
        import os
        import threading
        from pathlib import Path
        from tkinter import filedialog, messagebox
        from core import move_home, paths
        home, why = move_home.current_home(paths.ROOT)
        if home is None:
            self._controls_result(why, T.WARN)
            return
        picked = filedialog.askdirectory(parent=self.root, title="Choose where to move Starling (a folder called Starling is made inside it)",
                                         initialdir=str(home.parent.parent))
        if not picked:
            return
        new = move_home.with_starling_name(Path(picked))
        self._controls_result("Checking %s (counting how big Starling is)..." % new, T.WARN)

        def work():
            size = move_home.folder_size(home)
            ok, reason = move_home.check_target(home, new, size=size)
            self.root.after(0, lambda: confirm(ok, reason, size))

        def confirm(ok, reason, size):
            if not ok:
                self._controls_result(reason, T.BAD)
                return
            question = ("Move Starling from\n%s\nto\n%s ?\n\nShe is about %s. Starling closes, a small window copies everything and checks it "
                        "(a few minutes), then the old copy is deleted and she opens again. Do not turn the PC off while it runs. "
                        "If anything goes wrong she stays where she is now." % (home, new, move_home.gb(size)))
            if not messagebox.askyesno("Move Starling", question, parent=self.root):
                self._controls_result("Move cancelled. Nothing was changed.", T.MUTED)
                return
            started, text = move_home.start_move(home, new, os.environ.get("STARLING_LAUNCHER_EXE", ""))
            self._controls_result(text, T.GOOD if started else T.BAD)
            if started:
                self.root.after(800, self.close)
        threading.Thread(target=work, name="move-check", daemon=True).start()

    def _announce_update(self):
        """Puts 'update ready' in the window title once a new version has been downloaded, so it is not missed."""
        waiting = self.app.ensure_updates().waiting()
        if waiting and waiting != getattr(self, "_update_announced", None):
            self._update_announced = waiting
            self.root.title("%s  -  update %s ready: Updates page, Restart now" % (assistant_name(self.app.settings).upper(), waiting))

    def nav_plot(self, use_entry=True):
        """Navigation page: plot a neutron route without speaking."""
        typed = ""
        if use_entry and getattr(self, "nav_entry", None) is not None:
            typed = self.nav_entry.get().strip()
            if not typed:
                self._controls_result("Type a system name in the box first.", T.WARN)
                return
        self._controls_result(self.app.plot_route_now(typed), T.GOOD)

    def test_honk(self):
        """Exploration page: honk once, 4 seconds from now, so you can click back into Elite. She says what happened."""
        self._controls_result(self.app.honk_now(), T.WARN)

    def nav_next(self):
        self._controls_result(self.app.plot_next_now(), T.WARN)

    def nav_clear(self):
        self._controls_result(self.app.clear_route_now(), T.MUTED)

    def record_buttons(self):
        """Watches the buttons you press for a few seconds and saves a report into the recordings folder."""
        reader = self.app.ensure_buttons()
        if reader is None:
            self._controls_result("Button reading only works on Windows.", T.WARN)
            return
        if getattr(self, "_recording", False):
            return
        self._recording = True
        import threading
        seconds = int(self.model.settings.get("recorder.seconds", 20) or 20)
        count = int(self.model.settings.get("recorder.countdown", 5) or 5)
        say = lambda text, colour=None: self.root.after(0, lambda: self._controls_result(text, colour))
        self._controls_result("Recording starts in %d seconds. Go to Elite and do your button presses." % count, T.WARN)

        def work():
            try:
                from control.record_buttons import record_and_save
                txt, recording = record_and_save(
                    self.app, reader, "dashboard", seconds, count=count, out=lambda t: say(t.strip(), T.WARN),
                    flush=lambda: None)
                presses = sum(1 for e in recording.events if e["type"] == "down")
                say("Recorded %d button presses. Saved: %s  (send me that file)" % (presses, txt), T.GOOD)
            except Exception as error:
                self.app.log.exception("Recording failed")
                say("The recording failed: %s" % error, T.BAD)
            finally:
                self._recording = False
        threading.Thread(target=work, name="record-buttons", daemon=True).start()

    def learn_button(self):
        reader = self.app.ensure_buttons()
        if reader is None:
            self._controls_result("Button reading only works on Windows.", T.WARN)
            return
        self._controls_result("Press the key or button you want to use for push-to-talk now (6 seconds)...", T.WARN)
        self.root.update_idletasks()
        import threading

        def work():
            spec = reader.learn(seconds=6.0)
            self.root.after(0, lambda: self._learned(spec, reader))
        threading.Thread(target=work, name="learn", daemon=True).start()

    def _learned(self, spec, reader):
        if not spec:
            self._controls_result("Nothing was pressed. Try again.", T.WARN)
            return
        field = self.model.field("ptt.button")
        self._changed(self.model.set_value(field, spec))
        entry = getattr(self, "_w_ptt_button", None)
        if entry is not None:
            entry.delete(0, "end")
            entry.insert(0, spec)
        from control.inputs import describe
        note = "Push-to-talk button: " + describe(spec, reader.devices())
        if self.model.settings.get("ptt.mode", "off") == "off":
            note += ".  Now set 'Push-to-talk' above to Hold or Toggle."
        self._controls_result(note + "  (Save settings to keep it.)", T.GOOD)

    def show(self, page_id):
        if self.current:
            self.page_frames[self.current].grid_forget()
            if self.current in self.nav_buttons:
                self.nav_buttons[self.current].configure(fg_color="transparent", text_color=T.MUTED, border_color=T.BORDER_GLOW)
        self.current = page_id
        self.page_frames[page_id].grid(row=0, column=0, sticky="nsew")
        self._open_lazy(page_id)
        if page_id in self.nav_buttons:
            self.nav_buttons[page_id].configure(fg_color=T.PANEL, text_color=T.ACCENT, border_color=T.ACCENT)
        if page_id == "home":
            self._refresh_home()
        if page_id == "setup":
            self._refresh_setup(force=True)
        if page_id == "overlays":
            self._overlay_draw()
        self._draw_stars()
        if page_id == "voice":
            self._start_voice_poll()

    # ---- searching the settings ----
    def _search_typed(self, _event=None):
        if self._search_job is not None:
            self.root.after_cancel(self._search_job)
        self._search_job = self.root.after(250, self._run_search)

    def _run_search(self):
        self._search_job = None
        text = self.search_entry.get().strip()
        if len(text) < 2:
            if self.current == "search":
                self.show("home")
            return
        try:
            self._show_search(text, self.model.search(text))
        except Exception:
            log.exception("The settings search failed")

    def _show_search(self, text, results):
        ctk = self.ctk
        old = self.page_frames.pop("search", None)
        if old is not None:
            if self.current == "search":
                old.grid_forget()
            old.destroy()
        frame = ctk.CTkScrollableFrame(self.area, fg_color=T.BG, corner_radius=0)
        frame.grid_columnconfigure(0, weight=1)
        self.page_frames["search"] = frame
        words = ("%d match" % len(results) + ("" if len(results) == 1 else "es")) if results else "Nothing matches"
        ctk.CTkLabel(frame, text="%s for \u201C%s\u201D. Try fewer or simpler words (for example: voice, purple, gpu, overlay)." % (words, text),
                     font=self._font(), text_color=T.MUTED, anchor="w", justify="left", wraplength=720).grid(row=0, column=0, sticky="w", pady=(0, 12))
        for index, (page, field) in enumerate(results):
            card = self._card(frame)
            card.grid(row=index + 1, column=0, sticky="ew", pady=3)
            card.grid_columnconfigure(0, weight=1)
            owner = self.model.owner(page)
            names = {p.id: p.title for p in self.model.pages}
            where = names.get(owner, owner) + ("" if owner == page.id else "  \u203A  " + page.title)
            ctk.CTkLabel(card, text=field.label, font=self._font(bold=True), text_color=T.TEXT, anchor="w").grid(row=0, column=0, padx=16, pady=(8, 0), sticky="w")
            ctk.CTkLabel(card, text="On: " + where + ("   (under Advanced)" if field.advanced else ""), font=self._font(T.SMALL_SIZE), text_color=T.ACCENT,
                         anchor="w").grid(row=1, column=0, padx=16, pady=(0, 8), sticky="w")
            ctk.CTkButton(card, text="Show", width=80, font=self._font(), fg_color=T.PANEL, border_width=1, border_color=T.ACCENT_DIM, hover_color=T.PANEL_HOVER,
                          text_color=T.TEXT, command=lambda o=owner, p=page, f=field: self.goto_field(o, p, f)).grid(row=0, column=1, rowspan=2, padx=16, pady=8)
        self.show("search")

    def goto_field(self, owner, page, field):
        """Opens the page that holds a setting (and its Advanced section if it is in there) and scrolls to it."""
        self.show(owner)
        self._open_lazy(owner, everything=True)
        try:
            if field.advanced and page.id in self._advanced:
                self._advanced[page.id](True)
            self.root.update_idletasks()
            widget = getattr(self, "_w_" + field.key.replace(".", "_"), None)
            frame = self.page_frames.get(owner)
            if widget is not None and frame is not None:
                span = max(1, frame.winfo_height())
                offset = widget.winfo_rooty() - frame.winfo_rooty() - 60
                frame._parent_canvas.yview_moveto(max(0.0, min(1.0, offset / float(span))))
        except Exception:
            log.debug("Could not scroll to the setting", exc_info=True)

    def _changed(self, did_change):
        if did_change:
            self._update_note()

    def _update_note(self):
        if self.model.restart_needed():
            self.save_note.configure(text="Restart the app for some changes to take effect.", text_color=T.WARN)
        elif self.model.dirty():
            self.save_note.configure(text="Unsaved changes", text_color=T.WARN)
        else:
            self.save_note.configure(text="", text_color=T.MUTED)

    def save(self):
        ok, why = self.model.save()
        if ok:
            suffix = " Restart the app for some changes to take effect." if self.model.restart_needed() else ""
            self.save_note.configure(text="Saved." + suffix, text_color=T.GOOD)
        else:
            self.save_note.configure(text=why, text_color=T.BAD)

    def prepare_voice(self):
        self._controls_result(self.app.prepare_voice_now(), T.GOOD)
        self._start_voice_poll()

    # ---- the "Prepare her voice" progress bar ----
    def _build_voice_progress(self, frame, row):
        ctk = self.ctk
        box = ctk.CTkFrame(frame, fg_color=T.BG, corner_radius=0)
        box.grid(row=row, column=0, sticky="ew", pady=(16, 0))
        box.grid_columnconfigure(0, weight=1)
        self.voice_bar = ctk.CTkProgressBar(box, height=14, corner_radius=7, fg_color=T.PANEL, progress_color=T.ACCENT,
                                            border_width=1, border_color=T.BORDER)
        self.voice_bar.set(0)
        self.voice_bar.grid(row=0, column=0, sticky="ew")
        self.voice_label = ctk.CTkLabel(box, text="", font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w", justify="left")
        self.voice_label.grid(row=1, column=0, sticky="w", pady=(6, 0))
        self._voice_poll = None

    @staticmethod
    def _minutes_text(seconds):
        if seconds is None:
            return ""
        if seconds < 90:
            return " - under a minute left"
        return " - about %d minutes left" % round(seconds / 60.0)

    def _start_voice_poll(self):
        if getattr(self, "_voice_poll", "none") is None and self.current == "voice":
            self._voice_poll = self.root.after(0, self._poll_voice)

    def _poll_voice(self):
        self._voice_poll = None
        warmer = getattr(self.app, "warmer", None)
        bar = getattr(self, "voice_bar", None)
        if bar is None or self.current != "voice":
            return
        if warmer is None:
            self.voice_label.configure(text="Her voice is not running, so there is nothing to prepare.")
            return
        done, total, left = warmer.progress()
        if total:
            bar.set(done / float(total))
        finished = warmer.finished or (total and done >= total)
        if finished:
            bar.set(1.0 if total else 0)
            self.voice_label.configure(text=warmer.status(), text_color=T.GOOD)
            return                                                   # nothing more to watch
        if total:
            self.voice_label.configure(text="Preparing her voice: %d of %d lines ready (%d%%)%s" % (
                done, total, round(100.0 * done / total), self._minutes_text(left)), text_color=T.ACCENT)
        else:
            self.voice_label.configure(text=warmer.status(), text_color=T.MUTED)
        self._voice_poll = self.root.after(600, self._poll_voice)

    def test_voice(self):
        speech = self.app.speech
        if speech is None:
            self.save_note.configure(text="Her voice is switched off (turn on 'She speaks aloud' first and restart).",
                                     text_color=T.WARN)
            return
        speech.say(random.choice(TEST_LINES), priority="normal", event_name="dashboard.test")
        self.save_note.configure(text="Playing a test line...", text_color=T.MUTED)

    def reset_mood(self):
        mood = getattr(self.app, "mood", None)
        if mood is None:
            self.save_note.configure(text="Mood only works while her voice is on.", text_color=T.WARN)
            return
        mood.reset()
        self.save_note.configure(text="Her mood is back to neutral.", text_color=T.GOOD)

    def refresh_mics(self, page):
        for field in page.fields:
            if field.key == "stt.microphone":
                menu = getattr(self, "_w_stt_microphone", None)
                self.model.choices(field, refresh=True)
                if menu is not None:
                    menu.configure(values=self.model.labels(field))
                    menu.set(self.model.current_label(field))
                self.save_note.configure(text="Microphone list updated.", text_color=T.GOOD)

    def _window_moved(self, event=None):
        if event is None or event.widget is self.root:
            self._busy_until = time.monotonic() + 0.4

    def _tick(self):
        if time.monotonic() < self._busy_until:                      # being dragged: do nothing this second
            self.root.after(300, self._tick)
            return
        try:
            self._update_header()
            self._announce_update()
            if self.current == "home":
                self._refresh_home()
            elif self.current == "navigation":
                self._sync_bookmarks()
            elif self.current == "streaming":
                self._refresh_streaming()
            elif self.current == "setup":
                self._refresh_setup()
        except Exception:
            log.exception("Dashboard refresh failed")
        self.root.after(REFRESH_MS, self._tick)

    def test_bio_overlay(self):
        """Shows made-up planets for 10 seconds, so you can check where the box sits (save settings first)."""
        if self.model.dirty():
            self.model.save()
        if getattr(self, "bio_overlay", None) is not None:
            self.bio_overlay.show_test(10)

    def toggle_red_alert(self):
        alert = getattr(self.app, "red_alert", None)
        if alert is None:
            self.save_note.configure(text="Red alert is not ready yet (her voice has to be switched on).", text_color=T.WARN)
            return
        on = alert.toggle()
        self.save_note.configure(text="RED ALERT is ON" if alert.active else "Red alert is off", text_color=T.WARN if alert.active else T.MUTED)

    def test_red_alert(self):
        if self.model.dirty():
            self.model.save()
        if getattr(self, "red_alert_overlay", None) is not None:
            self.red_alert_overlay.show_test(8)

    def _watch_game(self):
        """Every couple of seconds: is Elite's window still there? When it has been gone a while every overlay hides (see ui/game_watch.py)."""
        try:
            self.game_watch.poll()
        except Exception:
            log.exception("The game watcher failed")
            return
        try:
            self.root.after(2000, self._watch_game)
        except Exception:
            pass

    def test_hologram(self):
        """Shows her hologram for 10 seconds and has her say a line, whatever the game is doing."""
        if self.model.dirty():
            self.model.save()
        if getattr(self, "hologram_window", None) is not None:
            self.hologram_window.show_test(10)

    def test_hologram_poses(self):
        """Shows her hologram and plays thinking, listening, pleased and both bored clips one after another."""
        if self.model.dirty():
            self.model.save()
        if getattr(self, "hologram_window", None) is not None:
            self.hologram_window.test_poses()

    def move_hologram(self):
        """Lets you drag her hologram where you want it for 90 seconds; double-click her to lock. The spot is remembered."""
        if self.model.dirty():
            self.model.save()
        if getattr(self, "hologram_window", None) is not None:
            self.hologram_window.start_move()

    # ---- the Overlays page: a picture of your screen with a box per overlay to drag ----
    def _build_overlay_canvas(self, frame, row):
        try:
            import tkinter as tk
            screen_w, screen_h = int(self.root.winfo_screenwidth()), int(self.root.winfo_screenheight())
        except Exception:
            log.exception("The Overlays picture could not be built")
            return row
        width = 640
        height = max(200, int(width * screen_h / max(1, screen_w)))
        self._ovl = {"screen": (screen_w, screen_h), "size": (width, height), "drag": None, "photo": None}
        canvas = tk.Canvas(frame, width=width, height=height, bg=T.PANEL, highlightthickness=1, highlightbackground=T.ACCENT_DIM, cursor="fleur")
        canvas.grid(row=row, column=0, sticky="w", pady=(0, 6))
        self._ovl["canvas"] = canvas
        for box in self._overlay_boxes():
            tag = "box_" + box.key
            canvas.tag_bind(tag, "<ButtonPress-1>", lambda e, b=box: self._overlay_down(b, e))
            canvas.tag_bind(tag, "<B1-Motion>", lambda e, b=box: self._overlay_move(b, e))
            canvas.tag_bind(tag, "<ButtonRelease-1>", lambda e, b=box: self._overlay_up(b, e))
        ctk = self.ctk
        ctk.CTkLabel(frame, text="Drag a box and let go: its place is saved and the real overlay moves to match. A box with (off) is switched off below.",
                     font=self._font(T.SMALL_SIZE), text_color=T.MUTED, anchor="w", justify="left", wraplength=720).grid(
            row=row + 1, column=0, sticky="w", pady=(0, 10))
        self._overlay_draw()
        return row + 2

    def _overlay_boxes(self):
        from ui import overlay_layout
        return overlay_layout.BOXES

    def _overlay_background(self):
        from PIL import Image, ImageTk
        from ui import overlay_layout
        width, height = self._ovl["size"]
        picture = None
        path = str(self.model.settings.get("overlay.preview_picture", "") or "")
        if path:
            try:
                picture = Image.open(path).convert("RGB").resize((width, height))
            except Exception:
                log.exception("Could not open the overlay preview picture")
        if picture is None:
            picture = overlay_layout.cockpit_picture(width, height)
        self._ovl["photo"] = ImageTk.PhotoImage(picture)
        return self._ovl["photo"]

    def _overlay_draw(self):
        ovl = getattr(self, "_ovl", None)
        if not ovl:
            return
        try:
            self._overlay_paint(ovl)
        except Exception:
            log.exception("Could not draw the Overlays picture")

    def _overlay_paint(self, ovl):
        from ui import overlay_layout
        canvas, settings = ovl["canvas"], self.model.settings
        canvas.delete("all")
        canvas.create_image(0, 0, image=self._overlay_background(), anchor="nw")
        screen_w, screen_h = ovl["screen"]
        width, height = ovl["size"]
        for box in overlay_layout.BOXES:
            x, y, w, h = overlay_layout.rect(box, settings, screen_w, screen_h)
            x1, y1, x2, y2 = x * width, y * height, (x + w) * width, (y + h) * height
            off = box.switch is not None and not settings.get(box.switch, False)
            tag = "box_" + box.key
            canvas.create_rectangle(x1, y1, x2, y2, outline=box.colour, width=2, fill=box.colour, stipple="gray25", dash=(4, 3) if off else (), tags=(tag,))
            canvas.create_text((x1 + x2) / 2, (y1 + y2) / 2, text=box.label + ("\n(off)" if off else ""), fill=box.colour, font=("Segoe UI", 9, "bold"),
                               justify="center", tags=(tag,))

    def _overlay_down(self, box, event):
        from ui import overlay_layout
        ovl = self._ovl
        screen_w, screen_h = ovl["screen"]
        width, height = ovl["size"]
        x, y, w, h = overlay_layout.rect(box, self.model.settings, screen_w, screen_h)
        ovl["drag"] = (box, event.x - x * width, event.y - y * height, w, h)

    def _overlay_move(self, box, event):
        ovl = self._ovl
        if not ovl["drag"]:
            return
        _box, dx, dy, w, h = ovl["drag"]
        width, height = ovl["size"]
        x = max(0, min(event.x - dx, width * (1 - w)))
        y = max(0, min(event.y - dy, height * (1 - h)))
        tag = "box_" + box.key
        items = ovl["canvas"].find_withtag(tag)
        if items:
            x1, y1, _x2, _y2 = ovl["canvas"].coords(items[0])
            ovl["canvas"].move(tag, x - x1, y - y1)

    def _overlay_up(self, box, event):
        from ui import overlay_layout
        ovl = self._ovl
        drag, ovl["drag"] = ovl["drag"], None
        if not drag:
            return
        _box, dx, dy, w, h = drag
        width, height = ovl["size"]
        try:
            values = overlay_layout.settings_for(box, (event.x - dx) / width, (event.y - dy) / height, w, h)
            for key, value in values.items():
                self.model.settings.set(key, value)
            self.model.settings.save()
        except Exception:
            log.exception("Could not save where the overlay was dropped")
        self._overlay_draw()

    def overlay_pick_picture(self):
        try:
            from tkinter import filedialog
            path = filedialog.askopenfilename(title="Pick a screenshot of your cockpit",
                                              filetypes=[("Pictures", "*.png *.jpg *.jpeg *.bmp"), ("All files", "*.*")])
        except Exception:
            log.exception("Could not open the file picker")
            return
        if path:
            self.model.settings.set("overlay.preview_picture", path)
            self.model.settings.save()
            self._overlay_draw()

    def overlay_clear_picture(self):
        self.model.settings.set("overlay.preview_picture", "")
        self.model.settings.save()
        self._overlay_draw()

    def test_route_overlay(self):
        """Shows a made-up Sol to Colonia route for 10 seconds, so you can check where the map sits (save settings first)."""
        if self.model.dirty():
            self.model.save()
        if getattr(self, "route_overlay", None) is not None:
            self.route_overlay.show_test(10)

    def close(self):
        if self.model.dirty():
            self.model.save()
        if getattr(self, "window_memory", None) is not None:
            self.window_memory.save()
        try:
            self.app.ensure_updates().stop()
        except Exception:
            pass
        self.root.destroy()

    def run(self):
        try:                                                  # the start-up window waits for this note instead of guessing
            from core import paths, single_instance
            self.root.after(1500, lambda: single_instance.mark_ready(paths.DATA_DIR))
        except Exception:
            pass
        self.root.mainloop()


def run_dashboard(app):
    """Open the window. Returns an exit code."""
    try:
        import customtkinter  # noqa: F401
    except ImportError:
        print(customtkinter_missing_message())
        return 1
    Dashboard(app).run()
    return 0
