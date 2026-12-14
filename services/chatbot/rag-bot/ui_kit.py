"""The shared look of the Services App and the setup window (tkinter only)."""
import base64
import io
import time
import tkinter as tk
from tkinter import font as tkfont, ttk

try:  # smooth corners and icons; the setup window may run before Pillow is installed
    from PIL import Image, ImageDraw
except ImportError:
    Image = ImageDraw = None

from guides import GUIDES, NEEDED, CHOICE

BG = '#f3f5f9'       # the page behind the cards
WHITE = '#ffffff'    # cards
PAD = 20             # inside a card
GAP = 16             # between cards
RADIUS = 10          # card corners
TEXT = '#0d1224'
MUTED = '#454d6b'
FAINT = '#656d8a'
BLUE = '#1e3a8a'     # the brand colour
BLUE_DARK = '#172554'
BLUE_SOFT = '#e5ebf7'
GREEN = '#067647'
GREEN_SOFT = '#dcfae6'
AMBER = '#b54708'
AMBER_SOFT = '#fef0c7'
RED = '#b42318'
RED_SOFT = '#fee4e2'
LINE = '#cbd3e0'       # borders and dividers
HEAD = '#ffffff'     # behind a section's title
OUTLINE = '#b4b9cf'
GREY_SOFT = '#eef0f7'
SIDE = '#ffffff'
SIDE_ACTIVE = '#e5ebf7'
SIDE_HOVER = '#eef2fa'
SIDE_TEXT = '#565c75'
SIDE_DIM = '#9a9fb5'
SIDE_ON = '#161935'   # headings on the light sidebar
FONT, SEMI = 'Segoe UI', 'Segoe UI Semibold'
ROW_ACTIVE = '#eef2fa'

# kind -> (fill, hover, text). A fill of None is the parent's colour (a text button).
BUTTONS = {  # fill, hover, text, outline
    'primary': (BLUE, '#172e6e', WHITE, None),
    'secondary': (WHITE, '#f1f2f9', TEXT, LINE),
    'soft': (WHITE, '#f1f2f9', TEXT, LINE),
    'quiet': (WHITE, '#f1f2f9', TEXT, LINE),
    'danger': (WHITE, RED_SOFT, RED, LINE),
    'quiet-danger': (WHITE, RED_SOFT, RED, LINE),
    'link': (None, '#f1f2f9', MUTED, None),
    'remove': (None, RED_SOFT, RED, None),  # delete: red words until hovered
    'confirm': (RED, '#912018', WHITE, None),  # second click of a delete
}
BUTTON_HEIGHT, BUTTON_WIDTH = 30, 96

def art(widget, key, draw, width, height, background):
    """A smooth picture: drawn four times larger, then scaled down. None without Pillow."""
    if Image is None:
        return None
    window = widget.winfo_toplevel()
    cache = window.__dict__.setdefault('_art', {})
    key = (key, width, height, background)
    if key not in cache:
        big = Image.new('RGB', (width * 4, height * 4), background)
        draw(ImageDraw.Draw(big), 4)
        data = io.BytesIO()
        big.resize((width, height), Image.LANCZOS).save(data, 'PNG')
        cache[key] = tk.PhotoImage(master=window, data=base64.b64encode(data.getvalue()))
    return cache[key]


def rounded(widget, width, height, radius, fill, background, outline=None):
    def draw(pen, s):
        pen.rounded_rectangle((0, 0, width * s - 1, height * s - 1), radius * s, fill=fill,
                              outline=outline, width=s if outline else 0)
    if Image is None:
        return plain_rounded(widget, int(width), int(height), radius, fill, background, outline)
    return art(widget, ('box', radius, fill, outline), draw, width, height, background)


def plain_rounded(widget, width, height, radius, fill, background, outline=None):
    """The same box drawn with tkinter alone, smoothing each edge pixel by how much of it is covered."""
    window = widget.winfo_toplevel()
    cache = window.__dict__.setdefault('_art', {})
    key = ('plain', width, height, radius, fill, background, outline)
    if key not in cache:
        radius = min(radius, width / 2, height / 2)
        half_w, half_h = width / 2, height / 2

        def colour(x, y):
            qx, qy = abs(x + 0.5 - half_w) - (half_w - radius), abs(y + 0.5 - half_h) - (half_h - radius)
            outside = (max(qx, 0) ** 2 + max(qy, 0) ** 2) ** 0.5 + min(max(qx, qy), 0) - radius
            covered, inside = (min(1.0, max(0.0, 0.5 - d)) for d in (outside, outside + 1))
            if not outline:
                return mix(background, fill, covered)
            return mix(mix(background, outline, covered), fill, inside)

        picture = tk.PhotoImage(master=window, width=width, height=height)
        picture.put(' '.join('{%s}' % ' '.join(colour(x, y) for x in range(width)) for y in range(height)))
        cache[key] = picture
    return cache[key]


class Button(tk.Canvas):
    """A flat rounded button that also works from the keyboard."""

    def __init__(self, parent, text='', command=None, kind='secondary', width=None, state='normal', height=None):
        height = self._height = BUTTON_HEIGHT  # one size everywhere; width and height arguments are hints
        self._font = tkfont.Font(family=SEMI, size=11)
        self._text, self._command, self._kind, self._state = text, command, kind, state
        self._hover = False
        super().__init__(parent, height=height, width=self._width(), bg=parent.cget('bg'),
                         highlightthickness=1, highlightbackground=parent.cget('bg'), highlightcolor=BLUE,
                         borderwidth=0, takefocus=1)
        for event, handler in (('<Enter>', lambda _e: self._set_hover(True)), ('<Leave>', lambda _e: self._set_hover(False)),
                               ('<ButtonRelease-1>', self._click), ('<Return>', self._invoke), ('<space>', self._invoke),
                               ('<Configure>', lambda _e: self._draw())):
            self.bind(event, handler)
        self._draw()

    def _width(self):
        if self._kind in ('link', 'remove'):
            return self._font.measure(self._text) + 12
        return max(BUTTON_WIDTH, self._font.measure(self._text) + 28)

    def _draw(self):
        self.delete('all')
        fill, hover, text, outline = BUTTONS[self._kind]
        if self._state == 'disabled':
            fill, text = None if fill is None else WHITE if outline else '#e5e7eb', '#8b919c'
        elif self._hover:
            fill = hover
        # winfo includes the 1px focus ring on each side; drawing runs from 1 to the asked size
        width, height = max(self.winfo_width() - 2, int(self['width'])), self._height
        picture = fill and rounded(self, width, height, 6, fill, self.cget('bg'), outline)
        if picture:
            self.create_image(1, 1, image=picture, anchor='nw')
        elif fill:  # doubled points keep the sides straight, so only the corners round
            left, top, w, h, r = 1, 1, width + 1, height + 1, 7
            points = (left + r, top, left + r, top, w - r, top, w - r, top, w, top, w, top + r, w, top + r,
                      w, h - r, w, h - r, w, h, w - r, h, w - r, h, left + r, h, left + r, h, left, h,
                      left, h - r, left, h - r, left, top + r, left, top + r, left, top)
            self.create_polygon(points, smooth=True, fill=fill, outline=outline or '')
        self.create_text(width // 2 + 1, height // 2 + 1, text=self._text, fill=text, font=self._font)
        super().configure(cursor='arrow' if self._state == 'disabled' else 'hand2')

    def _set_hover(self, value):
        self._hover = value
        self._draw()

    def _click(self, event):
        if 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
            self._invoke()

    def _invoke(self, _event=None):
        if self._state != 'disabled' and self._command:
            self._command()

    def configure(self, cnf=None, **options):
        text, state, command = options.pop('text', None), options.pop('state', None), options.pop('command', None)
        if command is not None:
            self._command = command
        if text is not None:
            self._text = text
            super().configure(width=self._width())
        if state is not None:
            self._state = str(state)
        result = super().configure(cnf, **options) if cnf or options else None
        self._draw()
        return result

    config = configure

    def invoke(self):
        self._invoke()


class ScrollFrame(ttk.Frame):
    """A page that scrolls when it is taller than the window. Put content in .inner."""

    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0, borderwidth=0)
        self.scrollbar = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview, style='Slim.Vertical.TScrollbar')
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.inner = tk.Frame(self.canvas, bg=BG)
        self.window = self.canvas.create_window((0, 0), window=self.inner, anchor='nw')
        self.inner.bind('<Configure>', self._update_region)
        self.canvas.bind('<Configure>', self._fit_width)
        self.canvas.bind('<Enter>', lambda _e: self.canvas.bind_all('<MouseWheel>', self._on_wheel))
        self.canvas.bind('<Leave>', lambda _e: self.canvas.unbind_all('<MouseWheel>'))
        self.canvas.pack(side='left', fill='both', expand=True)

    def _update_region(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))
        if self.inner.winfo_reqheight() > self.canvas.winfo_height() > 1:
            self.scrollbar.place(relx=1, rely=0, relheight=1, anchor='ne')
        else:
            self.scrollbar.place_forget()
            self.canvas.yview_moveto(0)

    def _fit_width(self, event):
        self.canvas.itemconfigure(self.window, width=event.width - 14)  # the scrollbar's gutter
        self._update_region()

    def _on_wheel(self, event):
        close_guide(self)
        if isinstance(event.widget, (tk.Text, ttk.Treeview, ttk.Combobox)):
            return None
        if self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-event.delta / 120) * 3, 'units')
        return 'break'


def style(window):
    """ttk styles for the widgets that stay ttk (entries, lists, progress bars)."""
    look = ttk.Style(window)
    try:
        look.theme_use('clam')
    except tk.TclError:
        return
    window.configure(bg=BG)
    window.option_add('*TCombobox*Listbox.font', (FONT, 12))
    look.configure('TFrame', background=BG)
    look.configure('TLabel', background=BG, foreground=TEXT, font=(FONT, 12))
    look.configure('Heading.TLabel', background=WHITE, foreground=TEXT, font=(SEMI, 17))
    look.configure('CardTitle.TLabel', background=WHITE, foreground=TEXT, font=(SEMI, 13))
    look.configure('Body.TLabel', background=WHITE, foreground=TEXT, font=(FONT, 12))
    look.configure('Muted.TLabel', background=WHITE, foreground=MUTED, font=(FONT, 11))
    look.configure('Page.TLabel', background=BG, foreground=MUTED, font=(FONT, 11))
    look.configure('Warn.TLabel', background=WHITE, foreground=AMBER, font=(SEMI, 11))
    look.configure('Error.TLabel', background=WHITE, foreground=RED, font=(SEMI, 12))
    look.configure('TEntry', fieldbackground=WHITE, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, padding=7)
    look.configure('TCombobox', fieldbackground=WHITE, background=WHITE, bordercolor=LINE, lightcolor=LINE,
                   darkcolor=LINE, arrowcolor=MUTED, padding=6)
    look.map('TCombobox', fieldbackground=[('readonly', WHITE)], selectbackground=[('readonly', WHITE)],
             foreground=[('readonly', TEXT)],
             selectforeground=[('readonly', TEXT)])
    look.configure('TCheckbutton', background=WHITE, foreground=TEXT, font=(FONT, 12))
    look.map('TCheckbutton', background=[('active', WHITE)])
    look.configure('Vertical.TScrollbar', background='#d5dbe8', troughcolor=BG, bordercolor=BG,
                   lightcolor='#d5dbe8', darkcolor='#d5dbe8', arrowcolor=MUTED)
    look.layout('Slim.Vertical.TScrollbar', [('Vertical.Scrollbar.trough', {'sticky': 'ns', 'children':
                [('Vertical.Scrollbar.thumb', {'expand': '1', 'sticky': 'nswe'})]})])
    look.configure('Slim.Vertical.TScrollbar', background='#d4d7de', troughcolor=BG, bordercolor=BG,
                   lightcolor='#d4d7de', darkcolor='#d4d7de', arrowsize=7, gripcount=0)
    look.configure('Blue.Horizontal.TProgressbar', troughcolor=GREY_SOFT, background=BLUE,
                   bordercolor=GREY_SOFT, lightcolor=BLUE, darkcolor=BLUE)
    look.configure('Treeview', background=WHITE, fieldbackground=WHITE, foreground=TEXT, rowheight=34,
                   font=(FONT, 11), borderwidth=0)
    look.configure('Treeview.Heading', background=GREY_SOFT, foreground=MUTED, font=(SEMI, 11), padding=9, relief='flat')


def round_corners(frame, radius=RADIUS, outline=LINE, top=None, solid=False):
    """Lay a smooth corner picture over each corner of a frame."""
    background, fill, size = frame.master.cget('bg'), frame.cget('bg'), radius * 2
    whole = rounded(frame, size * 2, size * 2, radius, fill, background, outline)
    header = rounded(frame, size * 2, size * 2, radius, top, background, outline) if top else whole
    if whole is None:
        return
    corners = []
    for x, y, anchor in ((0, 0, 'nw'), (1, 0, 'ne'), (0, 1, 'sw'), (1, 1, 'se')):
        corner = tk.PhotoImage(master=frame)
        left, top = x * (size * 2 - radius), y * (size * 2 - radius)
        corner.tk.call(corner, 'copy', header if solid or y == 0 else whole, '-from', left, top, left + radius, top + radius)
        label = tk.Label(frame, image=corner, borderwidth=0, highlightthickness=0, padx=0, pady=0, bg=background)
        label.picture = corner
        label.place(relx=x, rely=y, anchor=anchor, bordermode='outside')
        corners.append(label)

    def lift(_event=None):
        for corner_label in corners:
            if corner_label.winfo_exists():
                corner_label.lift()
    frame.bind('<Configure>', lift, add='+')
    # No after_idle here: a redraw can destroy the frame first, and the stale timer
    # would then run whichever new callback reused its name.
    frame.bind('<Map>', lift, add='+')


def card(parent, top=None, solid=False, **pack):
    frame = tk.Frame(parent, bg=WHITE, highlightbackground=LINE, highlightthickness=1)
    options = {'fill': 'x', 'pady': (0, 12)}
    options.update(pack)
    frame.pack(**options)
    round_corners(frame, top=top, solid=solid)
    return frame


def panel(parent, title=None, tag=None, guide=None, line=True):
    """A white box with an aligned heading; returns (head, body). Put head buttons on the right of head."""
    box = card(parent, top=HEAD if title else None, solid=not line, pady=(0, GAP))
    bar = tk.Frame(box, bg=HEAD)
    head = tk.Frame(bar, bg=HEAD)
    if title:
        bar.pack(fill='x')
        head.pack(fill='x', padx=PAD, pady=10)
        tk.Label(head, text=title, bg=HEAD, fg=TEXT, font=(SEMI, 13)).pack(side='left')
        if guide:
            Help(head, guide).pack(side='right', padx=(12, 0))
        if tag:
            tag_pill(head, tag).pack(side='left', padx=(10, 0))
        if line:
            tk.Frame(box, bg=LINE, height=1).pack(fill='x', padx=PAD)
    body = tk.Frame(box, bg=WHITE)
    if line:  # a title-only box has no white body
        body.pack(fill='x')
    return head, body


def column_lines(table, columns):
    """A thin line down the left edge of each of these grid columns."""
    rows = table.grid_size()[1]
    for column in columns if rows else ():
        for row in range(0, rows, 2):
            tk.Frame(table, bg=LINE, width=1, height=1).grid(row=row, column=column, sticky='nsw', pady=12)


class StepDot(tk.Canvas):
    """A numbered circle for one step of getting ready: done, current or waiting."""

    SIZE = 30

    def __init__(self, parent, number):
        super().__init__(parent, width=self.SIZE, height=self.SIZE, bg=parent.cget('bg'), highlightthickness=0, borderwidth=0)
        self.number = number
        self.set('waiting')

    def set(self, state):
        fill, ink, ring = {'done': (GREEN_SOFT, GREEN, None), 'current': (BLUE, WHITE, None),
                           'waiting': (WHITE, FAINT, LINE)}[state]
        self.delete('all')
        picture = rounded(self, self.SIZE, self.SIZE, self.SIZE / 2, fill, self.cget('bg'), ring)
        if picture:
            self.create_image(0, 0, image=picture, anchor='nw')
        else:
            self.create_oval(0, 0, self.SIZE - 1, self.SIZE - 1, fill=fill, outline=ring or fill)
        mark = '\u2713' if state == 'done' else str(self.number)
        self.create_text(self.SIZE // 2, self.SIZE // 2, text=mark, fill=ink, font=(SEMI, 11))


def divider(parent):
    tk.Frame(parent, bg=LINE, height=1).pack(fill='x', padx=PAD)


class Pill(tk.Label):
    """A status written as a coloured word."""

    def __init__(self, parent, text='', fg=MUTED):
        super().__init__(parent, bg=parent.cget('bg'), font=(SEMI, 11), borderwidth=0, padx=0, pady=0)
        self.configure(text=text, fg=fg)

    def configure(self, text=None, fg=None, bg=None, **options):
        if text is not None:
            options['text'] = text
        if fg is not None:
            options['fg'] = fg
        return super().configure(**options)

    config = configure


class Chip(tk.Label):
    """The header's status: words on a softly tinted capsule in the same colour."""

    def __init__(self, parent):
        super().__init__(parent, bg=parent.cget('bg'), fg=MUTED, font=(SEMI, 10), borderwidth=0,
                         padx=0, pady=0, compound='center')
        self._tint, self.rule = GREY_SOFT, None

    def configure(self, text=None, fg=None, bg=None, **options):
        if text is not None:
            options['text'] = text
        if fg is not None:
            options['fg'] = fg
        self._tint = bg or self._tint
        super().configure(**options)
        words = self.cget('text')
        width = tkfont.Font(family=SEMI, size=10).measure(words) + 22
        picture = rounded(self, width, 24, 12, self._tint, self.cget('bg')) if words else None
        super().configure(image=picture or '')
        if self.rule:
            if words and not self.rule.winfo_manager():
                self.rule.pack(side='right', fill='y', pady=14, after=self)
            elif not words:
                self.rule.pack_forget()

    config = configure


def pill(parent, text='', fg=MUTED, bg=None):
    return Pill(parent, text, fg)


def tag_pill(parent, tag):
    """A quiet Required / Selectable note, the same everywhere. Optional things carry no label."""
    words = '' if tag == 'Optional' else tag
    return tk.Label(parent, text=words, bg=parent.cget('bg'), fg=FAINT, font=(FONT, 9), borderwidth=0, padx=0)


def close_guide(widget):
    window = widget.winfo_toplevel()
    card = getattr(window, 'guide_card', None)
    if card is not None:
        window.guide_card = None
        card.destroy()


def open_guide(anchor, key):
    """A card that floats over the window beside `anchor`; nothing underneath moves."""
    window, info = anchor.winfo_toplevel(), GUIDES[key]
    close_guide(window)
    card = tk.Frame(window, bg=WHITE, highlightbackground='#9ca3af', highlightthickness=1)
    window.guide_card = card
    head = tk.Frame(card, bg=WHITE)
    head.pack(fill='x', padx=16, pady=(12, 0))
    tk.Label(head, text=info['title'], bg=WHITE, fg=TEXT, font=(SEMI, 14)).pack(side='left')
    if info['tag']:
        tag_pill(head, info['tag']).pack(side='left', padx=(8, 0))
    cross = tk.Label(head, text='Close', bg=WHITE, fg=MUTED, font=(FONT, 11), cursor='hand2', takefocus=1)
    cross.pack(side='right')
    for event in ('<ButtonRelease-1>', '<Return>', '<space>'):
        cross.bind(event, lambda _e: close_guide(window))
    for heading, text in (('Purpose', info['what']), ('Action', info['todo']), ('If omitted', info['skipped'])):
        if not text:
            continue
        tk.Label(card, text=heading, bg=WHITE, fg=MUTED, font=(SEMI, 10)).pack(anchor='w', padx=16, pady=(8, 0))
        tk.Label(card, text=text, bg=WHITE, fg=TEXT, font=(FONT, 11), wraplength=300, justify='left').pack(anchor='w', padx=16)
    actions = getattr(window, 'guide_actions', {})
    if info['action'] and info['action'][1] in actions:
        text, name = info['action']

        def act():
            close_guide(window)
            actions[name]()
        Button(card, text, act, 'primary', height=28).pack(anchor='w', padx=14, pady=(10, 0))
    tk.Frame(card, bg=WHITE, height=14).pack()
    window.update_idletasks()
    width, height = 336, card.winfo_reqheight()
    x = anchor.winfo_rootx() - window.winfo_rootx()
    y = anchor.winfo_rooty() - window.winfo_rooty() + anchor.winfo_height() + 6
    if y + height > window.winfo_height() - 8:  # no room below: open above
        y = max(8, y - height - anchor.winfo_height() - 12)
    card.place(x=max(8, min(x, window.winfo_width() - width - 12)), y=y, width=width)
    card.lift()


def _outside_click(event):
    widget = event.widget
    window = widget.winfo_toplevel() if hasattr(widget, 'winfo_toplevel') else None
    card = getattr(window, 'guide_card', None)
    if card is not None and not (str(widget) + '.').startswith(str(card) + '.'):
        close_guide(window)


class Help(tk.Canvas):
    """A small outlined circle that opens a guide card: "i" explains one item, "?" the whole page."""

    SIZE = 16

    def __init__(self, parent, key=None, mark='i'):
        super().__init__(parent, width=self.SIZE, height=self.SIZE, bg=parent.cget('bg'), cursor='hand2', takefocus=1,
                         borderwidth=0, highlightthickness=1, highlightbackground=parent.cget('bg'),
                         highlightcolor=BLUE)
        self._mark = mark
        self._command = (lambda: open_guide(self, key)) if key else None
        for event in ('<ButtonRelease-1>', '<Return>', '<space>'):
            self.bind(event, lambda _e: self.invoke())
        self.bind('<Enter>', lambda _e: self._draw(True))
        self.bind('<Leave>', lambda _e: self._draw(False))
        self._draw(False)

    def _draw(self, hover):
        self.delete('all')
        ink, ring, size = BLUE if hover else MUTED, BLUE if hover else LINE, self.SIZE
        picture = rounded(self, size, size, size / 2, WHITE, self.cget('bg'), ring)
        if picture:
            self.create_image(1, 1, image=picture, anchor='nw')
        else:
            self.create_oval(1, 1, size, size, fill=WHITE, outline=ring)
        self.create_text(size // 2 + 1, size // 2 + 1, text=self._mark, fill=ink, font=(SEMI, 8))

    def configure(self, cnf=None, **options):
        command = options.pop('command', None)
        if command is not None:
            self._command = command
        return super().configure(cnf, **options) if cnf or options else None

    config = configure

    def invoke(self):
        if self._command:
            self._command()


class MenuButton(tk.Canvas):
    """Three short lines that open a small dropdown, so a row shows one control instead of several.
    items = [(words, command, danger)]; a danger item takes a second click."""

    def __init__(self, parent, items):
        super().__init__(parent, width=34, height=28, bg=parent.cget('bg'), takefocus=1, borderwidth=0,
                         highlightthickness=1, highlightbackground=parent.cget('bg'), highlightcolor=BLUE)
        self.items, self.enabled, self.menu = list(items), True, None
        self._hover, self._was_open = False, False
        self.bind('<Enter>', lambda _e: self._over(True))
        self.bind('<Leave>', lambda _e: self._over(False))
        self.bind('<Button-1>', self._press)  # runs before the outside-click handler closes the menu
        self.bind('<ButtonRelease-1>', self._release)
        self.bind('<Return>', lambda _e: self.open())
        self.bind('<space>', lambda _e: self.open())
        self._paint()

    def _over(self, value):
        self._hover = value
        self._paint()

    def _showing(self):
        return self.menu is not None and getattr(self.winfo_toplevel(), 'guide_card', None) is self.menu

    def _press(self, _event):
        self._was_open = self._showing()

    def _release(self, _event):
        if not self._was_open:
            self.open()

    def set_enabled(self, value):
        self.enabled = value
        self.configure(cursor='hand2' if value else 'arrow')
        self._paint()

    def _paint(self):
        self.delete('all')
        lit = self.enabled and (self._hover or self._showing())
        picture = rounded(self, 34, 28, 6, '#eef2fa' if lit else WHITE, self.cget('bg'), LINE)
        if picture:
            self.create_image(1, 1, image=picture, anchor='nw')
        else:
            self.create_rectangle(1, 1, 34, 28, fill=WHITE, outline=LINE)
        ink = TEXT if self.enabled else '#b4b9c6'
        for y in (10, 15, 20):
            self.create_line(11, y, 25, y, fill=ink, width=2, capstyle='round')

    def open(self):
        if not self.enabled:
            return
        window = self.winfo_toplevel()
        close_guide(window)
        self.menu = menu = tk.Frame(window, bg=WHITE, highlightbackground='#9ca3af', highlightthickness=1)
        window.guide_card = menu  # closes like a guide card: outside click, Escape, page change
        self.entries = {}
        for words, command, danger in self.items:
            self._entry(words, command, danger)
        window.update_idletasks()
        width, height = 168, menu.winfo_reqheight()
        x = self.winfo_rootx() - window.winfo_rootx() + self.winfo_width() - width
        y = self.winfo_rooty() - window.winfo_rooty() + self.winfo_height() + 4
        if y + height > window.winfo_height() - 8:  # no room below: open above
            y -= height + self.winfo_height() + 8
        menu.place(x=max(8, x), y=max(8, y), width=width)
        menu.lift()
        self._paint()
        where = self.winfo_rooty()

        def watch():  # close if the row scrolls away or is redrawn
            if not menu.winfo_exists():
                if self.winfo_exists():
                    self._paint()
            elif not self.winfo_exists() or self.winfo_rooty() != where:
                close_guide(window)
                if self.winfo_exists():
                    self._paint()
            else:
                window.after(80, watch)
        window.after(80, watch)

    def _entry(self, words, command, danger):
        entry = tk.Label(self.menu, text=words, bg=WHITE, fg=RED if danger else TEXT, font=(SEMI, 11),
                         anchor='w', padx=12, pady=6, cursor='hand2', takefocus=1)
        entry.pack(fill='x', padx=4, pady=(4 if not self.entries else 0, 4))
        self.entries[words] = entry
        armed = []

        def pick(_event=None):
            if danger and not armed:  # first click only asks
                armed.append(time.monotonic())
                entry.configure(text='Confirm ' + words.lower(), bg=RED, fg=WHITE)
                return
            if danger and time.monotonic() - armed[0] < 0.4:  # a double click is not a confirmation
                return
            close_guide(self.winfo_toplevel())
            command()
        entry.bind('<Enter>', lambda _e: None if armed else entry.configure(bg=RED_SOFT if danger else '#eef2fa'))
        entry.bind('<Leave>', lambda _e: None if armed else entry.configure(bg=WHITE))
        for event in ('<ButtonRelease-1>', '<Return>', '<space>'):
            entry.bind(event, pick)


LABELS = {'AI models': 'Models', 'Services': 'Home'}  # page key -> what people read


# a sidebar entry that starts a group -> the group's heading
SECTIONS = {'Services': 'OVERVIEW', 'Setup': 'SYSTEM', 'Dev': 'DEVELOPER'}


def mix(start, end, amount):
    """The colour part of the way from start to end (both '#rrggbb')."""
    pairs = ((int(start[i:i + 2], 16), int(end[i:i + 2], 16)) for i in (1, 3, 5))
    return '#' + ''.join(f'{round(a + (b - a) * amount):02x}' for a, b in pairs)


def ease(amount):
    """Fast start, soft landing."""
    return 1 - (1 - amount) ** 3


def glide(widget, target, seconds=0.2):
    """Ease widget._level toward target, repainting each frame."""
    if widget._job:
        widget.after_cancel(widget._job)
        widget._job = None
    start, began = widget._level, []

    def frame():
        if not began:  # the clock starts once the window has caught up
            began.append(time.perf_counter())
        amount = min(1.0, (time.perf_counter() - began[0]) / seconds)
        widget._level = start + (target - start) * ease(amount)
        widget._paint()
        widget._job = None if amount >= 1.0 else widget.after(10, frame)
    widget._job = widget.after(1, frame)


class NavItem(tk.Canvas):
    """A sidebar entry: a name on a rounded highlight. Accepts command= and state= like a button."""

    def __init__(self, parent, name):
        super().__init__(parent, bg=SIDE, width=184, height=40, cursor='hand2', takefocus=1, highlightthickness=1,
                         highlightbackground=SIDE, highlightcolor=BLUE, borderwidth=0)
        self.name = name
        self._command, self._state, self._active, self._hover = None, 'normal', False, False
        self._level, self._job = 0.0, None
        for event, handler in (('<ButtonRelease-1>', self._invoke), ('<Return>', self._invoke), ('<space>', self._invoke),
                               ('<Enter>', lambda _e: self._over(True)), ('<Leave>', lambda _e: self._over(False)),
                               ('<Configure>', lambda _e: self._paint())):
            self.bind(event, handler)
        self._paint()

    def _invoke(self, _event=None):
        if self._state != 'disabled' and self._command:
            self._command()

    def _over(self, value):
        self._hover = value
        self._paint()

    def _paint(self):
        self.delete('all')
        off = self._state == 'disabled'
        level = self._level  # 0 = idle, 1 = current page; in between while switching
        base = SIDE_HOVER if self._hover and not off else SIDE
        fill = mix(base, BLUE, level)
        ink = mix(SIDE_DIM if off else SIDE_ON if self._hover else SIDE_TEXT, WHITE, level)
        width = max(self.winfo_width() - 2, 184)
        picture = rounded(self, width, 40, 10, fill, SIDE)
        if picture:
            self.create_image(1, 1, image=picture, anchor='nw')
        else:
            self.create_rectangle(1, 1, width, 40, fill=fill, outline=fill)
        self.create_text(15 + round(5 * level), 21, text=LABELS.get(self.name, self.name), fill=ink,
                         font=(SEMI if self._active else FONT, 12), anchor='w')

    def configure(self, command=None, state=None, cursor=None, active=None):
        self._command = command or self._command
        self._state = state or self._state
        changed = active is not None and active != self._active
        if active is not None:
            self._active = active
        tk.Canvas.configure(self, cursor=cursor or ('arrow' if self._state == 'disabled' else 'hand2'))
        if changed and self.winfo_ismapped():
            glide(self, 1.0 if self._active else 0.0)
        else:
            if not self._job:
                self._level = 1.0 if self._active else 0.0
            self._paint()


class Segments(tk.Canvas):
    """A segmented control: the chosen item sits on a white pill. Arrow keys move between items."""

    def __init__(self, parent, choices, command, selected=None):
        """choices = {key: label}"""
        font = tkfont.Font(family=SEMI, size=11)
        self.command, self.selected = command, selected or next(iter(choices))
        self.choices, self._font, x, self._spans = dict(choices), font, 4, {}
        for key, words in choices.items():
            width = font.measure(words) + 30
            self._spans[key] = (x, width)
            x += width + 2
        self._total = x + 2
        self._level, self._job = 0.0, None  # 0..1 of the way from the old tab to the new one
        self._from = self._spans[self.selected]
        super().__init__(parent, width=self._total, height=38, bg=parent.cget('bg'), highlightthickness=1,
                         highlightbackground=parent.cget('bg'), highlightcolor=BLUE, cursor='hand2', takefocus=1,
                         borderwidth=0)
        self.bind('<ButtonRelease-1>', self._click)
        self.bind('<Left>', lambda _e: self._step(-1))
        self.bind('<Right>', lambda _e: self._step(1))
        self.select(self.selected)

    def _click(self, event):
        for key, (x, width) in self._spans.items():
            if x <= event.x <= x + width:
                self.choose(key)

    def _step(self, by):
        keys = list(self.choices)
        self.choose(keys[(keys.index(self.selected) + by) % len(keys)])

    def select(self, key):
        if key != self.selected and self.winfo_ismapped():
            self._from = self._pill()
            self.selected, self._level = key, 0.0
            glide(self, 1.0, 0.18)
        else:
            self.selected = key
            if not self._job:
                self._from, self._level = self._spans[key], 1.0
            self._paint()

    def _pill(self):
        """Where the highlight is right now: (left, width)."""
        return tuple(round(a + (b - a) * self._level) for a, b in zip(self._from, self._spans[self.selected]))

    def _paint(self):
        self.delete('all')
        track, outside = '#e5e7f3', self.cget('bg')
        back = rounded(self, self._total, 38, 12, track, outside)
        if back:
            self.create_image(1, 1, image=back, anchor='nw')
        else:
            self.create_rectangle(1, 1, self._total, 38, fill=track, outline=track)
        x, width = self._pill()
        chosen = rounded(self, width, 30, 9, WHITE, track)
        if chosen:
            self.create_image(x, 5, image=chosen, anchor='nw')
        else:
            self.create_rectangle(x, 5, x + width, 35, fill=WHITE, outline=WHITE)
        for name, (left, wide) in self._spans.items():
            self.create_text(left + wide // 2, 20, text=self.choices[name], font=self._font,
                             fill=TEXT if name == self.selected else MUTED)

    def choose(self, key):
        self.select(key)
        self.command(key)


class Switch(tk.Canvas):
    """An on/off switch. Clicking asks command(); the caller then calls set() with the real state."""

    def __init__(self, parent, command):
        super().__init__(parent, width=44, height=26, bg=parent.cget('bg'), highlightthickness=1,
                         highlightbackground=parent.cget('bg'), highlightcolor=BLUE, takefocus=1, borderwidth=0)
        self.command, self.on, self.enabled = command, False, True
        self._level, self._job = 0.0, None
        for event in ('<ButtonRelease-1>', '<Return>', '<space>'):
            self.bind(event, self.invoke)
        self.set(False, False)

    def invoke(self, _event=None):
        if self.enabled:
            self.command()

    def set(self, on, enabled=True):
        changed = bool(on) != self.on
        self.on, self.enabled = bool(on), bool(enabled)
        self.configure(cursor='hand2' if enabled else 'arrow')
        if changed and self.winfo_ismapped():
            glide(self, 1.0 if self.on else 0.0)  # the knob slides across
        else:
            if not self._job:
                self._level = 1.0 if self.on else 0.0
            self._paint()

    def _paint(self):
        self.delete('all')
        off, full = ('#b9bdd3', BLUE) if self.enabled else ('#e2e4ee', '#a9b6d8')
        track = mix(off, full, self._level)
        knob = 3 + round(20 * self._level)

        def draw(pen, s):
            pen.rounded_rectangle((0, 0, 44 * s - 1, 24 * s - 1), 12 * s, fill=track)
            pen.ellipse((knob * s, 3 * s, (knob + 18) * s, 21 * s), fill=WHITE)
        picture = art(self, ('switch', track, knob), draw, 44, 24, self.cget('bg'))
        if picture:
            self.create_image(1, 2, image=picture, anchor='nw')
        else:
            self.create_rectangle(1, 2, 45, 26, fill=track, outline=track)
            self.create_oval(knob + 1, 5, knob + 19, 23, fill=WHITE, outline=WHITE)


class Shell:
    """The window frame both programs share: dark sidebar, page header, page body."""

    def __init__(self, window, items, footer=''):
        """items = names shown in the sidebar, in order."""
        self.window = window
        style(window)
        side = tk.Frame(window, bg=SIDE, width=212)
        side.pack(side='left', fill='y')
        side.pack_propagate(False)
        tk.Frame(window, bg=LINE, width=1).pack(side='left', fill='y')
        brand = tk.Frame(side, bg=SIDE)
        brand.pack(fill='x', padx=24, pady=(22, 16))
        tk.Label(brand, text='BosesBantay', bg=SIDE, fg=SIDE_ON, font=(SEMI, 16)).pack(anchor='w')
        tk.Label(brand, text='Services App', bg=SIDE, fg=SIDE_DIM, font=(FONT, 11)).pack(anchor='w')
        tk.Frame(side, bg=LINE, height=1).pack(fill='x')
        self.nav = {}
        for name in items:
            if name in SECTIONS:
                section = tk.Frame(side, bg=SIDE)
                section.pack(fill='x', padx=(26, 18), pady=(18, 6))
                tk.Label(section, text=SECTIONS[name], bg=SIDE, fg=SIDE_DIM, font=(SEMI, 9), borderwidth=0,
                         padx=0).pack(side='left')
                tk.Frame(section, bg=LINE, height=1).pack(side='left', fill='x', expand=True, padx=(10, 0), pady=(2, 0))
            item = NavItem(side, name)
            item.pack(fill='x', padx=12, pady=1)
            self.nav[name] = item
        self.side = side
        self.side_extra = tk.Frame(side, bg=SIDE)
        self.side_extra.pack(fill='x', padx=26, pady=(14, 0))
        if footer:
            tk.Label(side, text=footer, bg=SIDE, fg=SIDE_DIM, font=(FONT, 10), wraplength=180,
                     justify='left').pack(side='bottom', anchor='w', padx=18, pady=16)
        main = tk.Frame(window, bg=BG)
        main.pack(side='left', fill='both', expand=True)
        header = card(main, padx=28, pady=(16, 12))  # accent | title over hint | status
        self.guide_button = Help(header, mark='?')
        self.guide_button.pack(side='right', padx=(0, 18))
        self.badge = Chip(header)
        self.badge.pack(side='right', padx=14)
        self.badge.rule = tk.Frame(header, bg=LINE, width=1)
        titles = tk.Frame(header, bg=WHITE)
        titles.pack(side='left', padx=(PAD, 0), pady=15)
        line = tk.Frame(titles, bg=WHITE)
        line.pack(anchor='w')
        self.title = tk.Label(line, text='', bg=WHITE, fg=TEXT, font=(SEMI, 17), borderwidth=0, padx=0, pady=0)
        self.title.pack(side='left')
        self.subtitle = tk.Label(titles, text='', bg=WHITE, fg=MUTED, font=(FONT, 11), borderwidth=0, padx=0, pady=0)
        self.subtitle.pack(anchor='w', pady=(2, 0))
        window.bind_all('<Button-1>', _outside_click, add='+')
        window.bind_all('<Escape>', lambda _e: close_guide(window), add='+')
        self.body = tk.Frame(main, bg=BG)
        self.body.pack(fill='both', expand=True, padx=(28, 14), pady=(0, 14))

    def select(self, name, title=None, subtitle=''):
        close_guide(self.window)
        self.guide_button.configure(command=lambda: open_guide(self.guide_button, 'page:' + name))
        for label, button in self.nav.items():
            button.configure(active=label == name)
        self.title.configure(text=title or LABELS.get(name, name))
        self.subtitle.configure(text=subtitle)

    def set_badge(self, text, fg=MUTED, bg=GREY_SOFT):
        self.badge.configure(text=text, fg=fg, bg=bg)
