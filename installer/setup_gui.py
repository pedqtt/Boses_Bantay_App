"""Boses Bantay host setup, as a guided window (Windows 10/11, standard library only).

Same setup as setup_host.py, shown as a normal installer: Agreement > Requirements > Installing > Approve > Done.
Started by Setup-BosesBantay.cmd (through pythonw, so no black console window).

    pythonw setup_gui.py [--root FOLDER] [--skip-models] [--skip-tools] [--dry-run]

If anything goes wrong while starting, the error is written to
%TEMP%\\BosesBantay-setup-error.txt and shown in a message box.
"""
import argparse
import os
import platform
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk
except ImportError:  # the window needs tkinter; the tests only need the logic below
    tk = filedialog = messagebox = scrolledtext = ttk = None

import setup_host as setup

# The look and the model list are the Services App's own (inside the package, or the repository).
for _folder in (Path(__file__).resolve().parent / 'app/boses-bantay-mobile/services/chatbot/rag-bot',
                Path(__file__).resolve().parent.parent / 'services/chatbot/rag-bot'):
    if _folder.is_dir():
        sys.path.append(str(_folder))
        break

import model_manager as models

try:
    import ui_kit as kit
except ImportError:  # no tkinter
    kit = None

ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')


def clean(line):
    """A line of tool output without colour codes and edge spaces."""
    return ANSI.sub('', str(line)).strip()


def is_progress(line):
    """Download/progress lines repeat many times a second; the log keeps only the latest."""
    return bool(re.search(r'\d+(\.\d+)?\s*%|[█▒░]|\d+(\.\d+)?\s*[KMG]B\s*/', line))


class SetupWorker:
    """Runs setup_host.run_setup on a background thread and reports through a queue:
    ('say', text) ('detail', text) ('step', n) ('progress', (n, fraction)) ('ask', error) ('done', exit_code)."""

    def __init__(self, root, package, skip_models=False, skip_tools=False, dry_run=False, chat_model=None, speech_model=None):
        self.root, self.package = Path(root), Path(package)
        self.flags = dict(skip_models=skip_models, skip_tools=skip_tools, dry_run=dry_run)
        if chat_model:
            self.flags['chat_model'] = chat_model
        if speech_model:
            self.flags['speech_model'] = speech_model
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self._answer, self._answered = None, threading.Event()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def stop(self):
        self.cancel.set()

    def answer(self, value):
        """value = (code, name) to enroll, or None to skip."""
        self._answer = value
        self._answered.set()

    def _enrollment(self, error):
        self._answered.clear()
        self.events.put(('ask', error))
        while not self._answered.wait(0.2):
            if self.cancel.is_set():
                return None
        return self._answer

    def _run(self):
        put = self.events.put
        try:
            code = setup.run_setup(
                self.root, self.package, say=lambda text: put(('say', text)),
                detail=lambda text: put(('detail', text)), cancel=self.cancel,
                step=lambda n: put(('step', n)), enrollment=self._enrollment,
                progress=lambda n, fraction: put(('progress', (n, fraction))), **self.flags)
        except Exception as error:  # never leave the window waiting forever
            put(('say', f'\nSetup stopped: {error}'))
            code = 1
        put(('done', code))


# The same palette and fonts as the Services App (ui_kit.py)
BG, WHITE, TEXT, MUTED, BLUE = '#f3f5f9', '#ffffff', '#0d1224', '#454d6b', '#1e3a8a'
GREEN, AMBER, RED, LINE = '#067647', '#b54708', '#b42318', '#e0e3ef'
FONT, SEMI = 'Segoe UI', 'Segoe UI Semibold'
NAV = ('Agreement', 'Requirements', 'Installing', 'Approve', 'Done')
TERMS = (
    ('Purpose',
     ('This installation configures the computer as a Boses Bantay host, which processes resident chat and '
      'voice-report requests for the barangay service.',)),
    ('System Requirements',
     ('Windows 10 or 11 with an internet connection.',
      'Python 3.10 to 3.12 (installed automatically if absent).',
      'A new computer needs up to 16 GB of free disk space, including the AI models.',
      'An NVIDIA graphics card is optional and speeds up transcription.')),
    ('Third-Party Software',
     ('Setup will install, where absent, Python, Ollama (AI model engine), Ngrok (public service address), '
      'together with the required Python libraries.',
      'Setup will accept the licence terms of these products on your behalf. Each remains subject to its '
      "publisher's terms.")),
    ('Changes to This Computer',
     ('Application files, settings and AI models are stored in the selected install folder.',
      'A "Boses Bantay Services" shortcut is added to the desktop.',
      'Local services use ports 8000, 8503 and 11435.')),
    ('AI Models',
     ('AI models are not included in Setup. They are downloaded later from the Models page of the application.',)),
    ('Enrollment',
     ('A one-time code issued by a System Administrator is required before this computer may serve residents.',
      "The computer's identity is stored encrypted for the current Windows user.")),
    ('Data and Privacy',
     ('The administrator receives the computer name, Windows version, application version, service status and '
      'the names of installed AI models, updated about every 20 seconds while services run.',
      'Resident chat sessions are stored in the Boses Bantay online database (Supabase).',
      'Voice recordings are saved temporarily for transcription and then deleted.',
      'Service logs are kept in the install folder.')),
    ('Responsibilities',
     ('The operator shall use only an approved computer and keep it secured, powered on and online while it '
      'serves residents.',
      'Resident information shall be kept confidential in accordance with the Data Privacy Act of 2012 '
      '(Republic Act No. 10173).')),
    ('Revocation and Removal',
     ('The administrator may revoke this computer at any time.',
      'To remove the application, delete the install folder and the desktop shortcut. Third-party tools may be '
      'uninstalled from Windows Settings.')),
)
STEP_DETAILS = ('Python version and graphics card', 'Ollama, Ngrok', 'Services App and speech service',
                'Libraries and local settings', 'Installed later, in the app', 'Boses Bantay Services')
GREY = '#e6e9f0'  # hairlines inside a list
SIDE_WIDTH, ROW = 212, 46  # the step list
SPARE_MB = 1024  # room to leave free beyond the measured sizes
# Measured sizes in MB: (download, space on disk). Tools and libraries from their publishers, December 2026.
SIZES = {'ollama': (1950, 3472), 'ngrok': (10, 24),
         'libraries-gpu': (1450, 2660), 'libraries-cpu': (184, 710)}
MODEL_MB = {'qwen3:4b': 2382, 'nomic-embed-text': 262, 'small': 464, 'large-v3': 2948}
TOOLS = ('ollama', 'ngrok')
PRESENT_MB = {'python': 145, 'winget': 145}  # always there by the time this window opens; never added to the total


def gb(mb):
    return f'{mb / 1024:.1f} GB' if mb >= 1000 else f'{mb:.0f} MB'


def space_needed(missing, gpu, models):
    """missing = tools and 'packages' still to install; models = model names still to download.
    Tools and download caches go on the Windows drive; libraries and models in the install folder."""
    rows, download, system, folder = {}, 0, 0, 0
    for tool in TOOLS:
        if tool in missing:
            fetched, size = SIZES[tool]
            rows[tool], download, system = size, download + fetched, system + size + fetched
    if 'packages' in missing:
        fetched, size = SIZES['libraries-gpu' if gpu else 'libraries-cpu']
        rows['packages'], download = size, download + fetched
        system, folder = system + fetched, folder + size  # pip keeps what it downloaded
    wanted = sum(MODEL_MB[name] for name in models)
    if wanted:
        rows['models'], download, folder = wanted, download + wanted, folder + wanted
    return {'rows': rows, 'download': download, 'system': system, 'folder': folder, 'total': system + folder,
            'models': wanted}


def disk_sizes(gpu):
    """What each component occupies on disk, installed or not."""
    models = setup.required_ollama_models() + [setup.whisper_choice(gpu)['WHISPER_MODEL']]
    return {**PRESENT_MB, **{tool: SIZES[tool][1] for tool in TOOLS},
            'packages': SIZES['libraries-gpu' if gpu else 'libraries-cpu'][1],
            'models': sum(MODEL_MB[name] for name in models)}


def missing_models(root, gpu):
    dirs, speech = setup.model_dirs(root), setup.whisper_choice(gpu)['WHISPER_MODEL']
    names = [name for name in setup.required_ollama_models() if not setup.ollama_model_complete(dirs['ollama'], name)]
    return names + ([] if setup.whisper_model_present(dirs['hf'], speech) else [speech])


def startup_action(root, package, force_setup=False):
    """'app' when this computer is already set up with this very package, else 'setup'."""
    if force_setup or not setup.is_installed(root):
        return 'setup'
    version = setup.package_version(package)
    if version and setup.installed_version(root) != version:
        return 'setup'  # a newer setup package: run it again; finished steps are skipped
    return 'app'


# key, name, what it is for (shown on the first screen)
REQUIREMENTS = (
    ('python', 'Python 3.10 to 3.12', 'Application runtime'),
    ('winget', 'Windows Package Manager', 'Installs the tools'),
    ('ollama', 'Ollama', 'AI model engine'),
    ('ngrok', 'Ngrok', 'Public service address'),
    ('packages', 'Python packages', 'Chatbot and speech libraries'),
    ('gpu', 'NVIDIA graphics card', 'Faster transcription (optional)'),
    ('models', 'AI models', 'Chat and speech models'),
)


def error_report(failure, root):
    """The failure and the last log lines. Enrollment codes are hidden."""
    path = Path(root) / '.private' / 'setup.log'
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()[-60:]
    except OSError:
        lines = ['(no setup log was written)']
    tail = re.sub(r'(?<= enroll )\S+', '[hidden]', '\n'.join(lines))
    return f'{failure}\nLog file: {path}\n\n{tail}\n'


def requirement_checks(root):
    """Yields (key, status words, kind) for this computer; kind is ok, todo, missing or note."""
    tool = lambda found: ('Installed', 'ok') if found else ('Will be installed', 'todo')
    version = '.'.join(str(part) for part in sys.version_info[:3])
    supported = (3, 10) <= sys.version_info[:2] <= (3, 12)
    yield 'python', f'Installed ({version})' if supported else f'{version} not supported', 'ok' if supported else 'missing'
    found = {'ollama': bool(setup.find_tool('ollama'))}
    yield ('ollama', *tool(found['ollama']))
    found['ngrok'] = bool(setup.ngrok_ready())  # runs the agent to read its version
    old = not found['ngrok'] and bool(setup.find_tool('ngrok'))
    yield ('ngrok', 'Will be updated', 'todo') if old else ('ngrok', *tool(found['ngrok']))
    if shutil.which('winget'):
        yield 'winget', 'Installed', 'ok'
    elif found['ollama'] and found['ngrok']:
        yield 'winget', 'Not needed', 'note'
    else:
        yield 'winget', 'Not found (downloading directly)', 'note'
    yield ('packages', *tool(setup.is_installed(root)))
    gpu = setup.has_nvidia_gpu(None)
    yield 'gpu', 'Found' if gpu else 'Not found', 'ok' if gpu else 'note'
    needed = missing_models(root, gpu)
    yield 'models', 'After setup' if needed else 'Installed', 'note' if needed else 'ok'
    yield 'space', (gpu, needed), 'data'


class Installer:
    def __init__(self, root, package, **flags):
        self.install_root = Path(root)
        self.package, self.flags = package, flags
        self.worker = None
        self.step_widgets = []
        self.failure, self.current_step, self.need = '', 1, None
        self.window = tk.Tk()
        self.window.title('BosesBantay Setup')
        self.window.minsize(900, 700)
        self.center(900, 700)
        self.window.protocol('WM_DELETE_WINDOW', self.on_close)
        kit.style(self.window)
        self.window.configure(bg=WHITE)
        self.stage = ('Agreement', False)
        side = tk.Frame(self.window, bg=BG, width=SIDE_WIDTH)
        side.pack(side='left', fill='y')
        side.pack_propagate(False)
        tk.Label(side, text='BosesBantay', bg=BG, fg=TEXT, font=(SEMI, 15)).pack(anchor='w', padx=24, pady=(24, 0))
        tk.Label(side, text='Setup', bg=BG, fg=MUTED, font=(FONT, 11)).pack(anchor='w', padx=24)
        tk.Frame(side, bg=kit.LINE, height=1).pack(fill='x', pady=(18, 14))
        self.steps = tk.Canvas(side, bg=BG, width=SIDE_WIDTH, height=len(NAV) * ROW, highlightthickness=0, borderwidth=0)
        self.steps.pack(fill='x')
        self.count = tk.Label(side, text='', bg=BG, fg=MUTED, font=(FONT, 10))
        self.count.pack(side='bottom', anchor='w', padx=24, pady=22)
        tk.Frame(self.window, bg=kit.LINE, width=1).pack(side='left', fill='y')
        self.main = tk.Frame(self.window, bg=WHITE)
        self.main.pack(side='left', fill='both', expand=True)
        self.footer = tk.Frame(self.main, bg=WHITE)
        self.footer.pack(side='bottom', fill='x')
        self.page = None
        self.agree_var = tk.StringVar(value='')
        self.show_terms()

    # ---------------------------------------------------------------- look
    def center(self, width, height):
        try:
            x = (self.window.winfo_screenwidth() - width) // 2
            y = max((self.window.winfo_screenheight() - height) // 3, 0)
            self.window.geometry(f'{width}x{height}+{x}+{y}')
        except Exception:
            self.window.geometry(f'{width}x{height}')

    def rule(self, parent, **pack):
        line = tk.Frame(parent, bg=kit.LINE, height=1)
        line.pack(fill='x', **pack)
        return line

    def text(self, parent, words='', fg=TEXT, size=11, bold=False, wrap=620, **pack):
        options = dict(anchor='w', fill='x')
        options.update(pack)
        label = tk.Label(parent, text=words, bg=WHITE, fg=fg, font=(SEMI if bold else FONT, size), anchor='w',
                         justify='left', wraplength=wrap, borderwidth=0, padx=0)
        label.pack(**options)
        return label

    def paint_steps(self):
        """The steps as a timeline: a track that fills as you go, the current one on a soft highlight."""
        step, finished = self.stage
        current = NAV.index(step)
        self.count.configure(text='Completed' if finished else f'Step {current + 1} of {len(NAV)}')
        self.steps.delete('all')
        size, x = 22, 26
        for index, name in enumerate(NAV):
            done = finished or index < current
            now = not done and index == current
            middle = index * ROW + ROW // 2
            if index < len(NAV) - 1:
                self.steps.create_line(x + size // 2, middle + size // 2 + 4, x + size // 2, middle + ROW - size // 2 - 4,
                                       width=2, fill=BLUE if done else kit.LINE)
            picture = kit.rounded(self.steps, size, size, size / 2, BLUE if done or now else WHITE, BG,
                                  None if done or now else kit.LINE)
            self.steps.create_image(x, middle - size // 2, image=picture, anchor='nw')
            self.steps.create_text(x + size // 2, middle, text='\u2713' if done else str(index + 1),
                                   fill=WHITE if done or now else MUTED, font=(SEMI, 9))
            self.steps.create_text(x + size + 14, middle, text=name, anchor='w',
                                   fill=BLUE if now else TEXT if done else MUTED, font=(SEMI if now else FONT, 11))

    def new_page(self, step, title, subtitle='', finished=False):
        self.stage = (step, finished)
        self.paint_steps()
        self.step_widgets = []
        if self.page is not None:
            self.page.destroy()
        for child in list(self.footer.winfo_children()):
            child.destroy()
        self.page = tk.Frame(self.main, bg=WHITE)
        self.page.pack(fill='both', expand=True, padx=32, pady=(18, 0))
        self.text(self.page, title, size=17, bold=True)
        if subtitle:
            self.text(self.page, subtitle, fg=MUTED, pady=(2, 0))
        self.rule(self.page, pady=(12, 12))
        return self.page

    def buttons(self, *items, note=''):
        """items = (label, command, primary?) left to right, at the bottom right."""
        self.rule(self.footer)
        bar = tk.Frame(self.footer, bg=WHITE)
        bar.pack(fill='x', padx=32, pady=14)
        made = []
        for label, command, *primary in reversed(items):
            button = kit.Button(bar, label, command, 'primary' if primary and primary[0] else 'secondary')
            button.pack(side='right', padx=(8, 0))
            made.append(button)
        if note:
            tk.Label(bar, text=note, bg=WHITE, fg=MUTED, font=(FONT, 10)).pack(side='left')
        return list(reversed(made))

    # -------------------------------------------------------------- agreement
    def show_terms(self):
        page = self.new_page('Agreement', 'Installation Agreement', 'Read the agreement, then choose an option below.')
        self.next_button = self.buttons(('Cancel', self.window.destroy), ('Next', self.show_welcome, True))[1]
        look = ttk.Style(self.window)
        look.configure('Agree.TRadiobutton', background=WHITE, foreground=TEXT, font=(FONT, 11), focuscolor=BLUE,
                       indicatorsize=14, indicatormargin=(0, 0, 8, 0))
        look.map('Agree.TRadiobutton', background=[('active', WHITE)], indicatorforeground=[('selected', BLUE)])
        row = tk.Frame(page, bg=WHITE)
        row.pack(side='bottom', fill='x', pady=(10, 14))  # placed first, so the box never hides it
        for value, words in (('yes', 'I agree to these terms'), ('no', 'I do not agree')):
            ttk.Radiobutton(row, text=words, value=value, variable=self.agree_var, style='Agree.TRadiobutton',
                            command=self.update_agreement).pack(side='left', padx=(0, 28))
        self.read_hint = tk.Label(row, text='Scroll to read all sections', bg=WHITE, fg=MUTED, font=(FONT, 10), padx=0)
        self.read_hint.pack(side='right')
        self.terms_box(page)
        self.update_agreement()

    def terms_box(self, parent):
        """The whole agreement as a numbered document in a scrolling, read-only box."""
        holder = tk.Frame(parent, bg=kit.LINE, padx=1, pady=1)
        holder.pack(fill='both', expand=True)
        box = tk.Text(holder, height=10, wrap='word', bg=WHITE, fg=MUTED, font=(FONT, 11), relief='flat',
                      borderwidth=0, highlightthickness=0, padx=22, pady=14, cursor='arrow')
        scroll = ttk.Scrollbar(holder, orient='vertical', command=box.yview, style='Slim.Vertical.TScrollbar')

        def moved(first, last):
            scroll.set(first, last)
            if float(last) >= 0.995:  # the reader reached the end
                self.read_hint.configure(text='End of agreement', fg=GREEN)

        box.configure(yscrollcommand=moved)
        scroll.pack(side='right', fill='y')
        box.pack(side='left', fill='both', expand=True)
        box.tag_configure('name', foreground=TEXT, font=(SEMI, 12), justify='center')
        box.tag_configure('sub', foreground=MUTED, font=(FONT, 10), justify='center', spacing3=8)
        box.tag_configure('title', foreground=TEXT, font=(SEMI, 11), spacing1=14, spacing3=4)
        box.tag_configure('item', lmargin1=4, lmargin2=34, spacing3=5, tabs=(34,))
        box.insert('end', 'BOSES BANTAY HOST INSTALLATION AGREEMENT\n', 'name')
        box.insert('end', 'Between the operator of this computer and the Boses Bantay System Administrator\n', 'sub')
        for number, (title, items) in enumerate(TERMS, start=1):
            box.insert('end', f'{number}.  {title.upper()}\n', 'title')
            for index, words in enumerate(items, start=1):
                box.insert('end', f'{number}.{index}\t{words}\n', 'item')
        box.configure(state='disabled')
        self.terms_text = box

    def update_agreement(self):
        """Next opens only after 'I agree'."""
        self.next_button.configure(state='normal' if self.agree_var.get() == 'yes' else 'disabled')

    # ----------------------------------------------------------- requirements
    def show_welcome(self):
        page = self.new_page('Requirements', 'System Requirements', 'What this computer has, and what Setup will add.')
        self.install_button = self.buttons(
            ('Cancel', self.window.destroy), ('Back', self.show_terms), ('Install', self.begin, True),
            note='Select Yes if Windows asks for permission.')[2]
        totals = tk.Frame(page, bg=WHITE)
        totals.pack(fill='x')
        self.need_value, self.need_note = self.total(totals, 'Space needed')
        self.download_value, self.download_note = self.total(totals, 'To download')
        self.space_label, self.drive_note = self.total(totals, 'Free on this drive', last=True)

        table = tk.Frame(page, bg=WHITE)
        table.pack(fill='x', pady=(8, 0))
        table.columnconfigure(0, minsize=196)
        table.columnconfigure(1, weight=1)
        table.columnconfigure(2, minsize=70)
        table.columnconfigure(3, minsize=132)
        self.status_labels, self.size_labels, self.group_totals = {}, {}, []
        names = {key: (name, use) for key, name, use in REQUIREMENTS}
        line = 0
        for group, keys in (('SOFTWARE', ('python', 'winget', 'ollama', 'ngrok', 'packages')),
                            ('HARDWARE AND MODELS', ('gpu', 'models'))):
            for column, words in ((0, group), (2, 'Size'), (3, 'Status')):
                tk.Label(table, text=words, bg=WHITE, fg=MUTED, font=(SEMI, 9), padx=0).grid(
                    row=line, column=column, sticky='e' if column > 1 else 'w', pady=(6, 1))
            tk.Frame(table, bg=kit.LINE, height=1).grid(row=line + 1, column=0, columnspan=4, sticky='ew')
            line += 2
            for key in keys:
                name, use = names[key]
                tk.Label(table, text=name, bg=WHITE, fg=TEXT, font=(SEMI, 10), padx=0).grid(row=line, column=0, sticky='w', pady=2)
                tk.Label(table, text=use, bg=WHITE, fg=MUTED, font=(FONT, 10)).grid(row=line, column=1, sticky='w')
                size = tk.Label(table, text='', bg=WHITE, fg=TEXT, font=(FONT, 10), padx=0)
                size.grid(row=line, column=2, sticky='e')
                status = tk.Label(table, text='Checking...', bg=WHITE, fg=MUTED, font=(SEMI, 10), padx=0)
                status.grid(row=line, column=3, sticky='e')
                tk.Frame(table, bg=GREY, height=1).grid(row=line + 1, column=0, columnspan=4, sticky='ew')
                self.status_labels[key], self.size_labels[key] = status, size
                line += 2
            words = 'Total software' if group == 'SOFTWARE' else 'Total models'
            tk.Label(table, text=words, bg=WHITE, fg=TEXT, font=(SEMI, 10), padx=0).grid(row=line, column=0, sticky='w', pady=2)
            amount = tk.Label(table, text='...', bg=WHITE, fg=BLUE, font=(SEMI, 11), padx=0)
            amount.grid(row=line, column=2, sticky='e')
            self.group_totals.append((keys, amount))
            line += 1
        tk.Frame(table, bg=TEXT, height=1).grid(row=line, column=0, columnspan=4, sticky='ew', pady=(6, 0))
        tk.Label(table, text='TOTAL', bg=WHITE, fg=TEXT, font=(SEMI, 11), padx=0).grid(row=line + 1, column=0, sticky='w', pady=3)
        tk.Label(table, text='All software and models', bg=WHITE, fg=MUTED, font=(FONT, 10)).grid(row=line + 1, column=1, sticky='w')
        self.grand_total = tk.Label(table, text='...', bg=WHITE, fg=BLUE, font=(SEMI, 13), padx=0)
        self.grand_total.grid(row=line + 1, column=2, sticky='e')
        self.need = None

        row = tk.Frame(page, bg=WHITE)
        row.pack(fill='x', pady=(12, 0))
        tk.Label(row, text='Install to', bg=WHITE, fg=TEXT, font=(SEMI, 10), padx=0).pack(side='left', padx=(0, 12))
        self.folder_var = tk.StringVar(value=str(self.install_root))
        kit.Button(row, 'Change...', self.choose_folder).pack(side='right', padx=(8, 0))
        ttk.Entry(row, textvariable=self.folder_var, state='readonly').pack(side='left', fill='x', expand=True)
        self.space_warning = ttk.Label(page, text='', style='Warn.TLabel', wraplength=620, justify='left')
        self.update_space()
        self.check_requirements()

    def total(self, parent, title, last=False):
        """One figure in the summary strip; returns (value label, note label)."""
        box = kit.card(parent, side='left', fill='x', expand=True, pady=0, padx=(0, 0 if last else 10))
        tk.Label(box, text=title, bg=WHITE, fg=MUTED, font=(FONT, 9), padx=0).pack(anchor='w', padx=14, pady=(7, 0))
        value = tk.Label(box, text='...', bg=WHITE, fg=TEXT, font=(SEMI, 15), padx=0, pady=0)
        value.pack(anchor='w', padx=14)
        note = tk.Label(box, text=' ', bg=WHITE, fg=MUTED, font=(FONT, 9), padx=0)
        note.pack(anchor='w', padx=14, pady=(0, 7))
        return value, note

    def check_requirements(self):
        """Look for each tool without freezing the window."""
        results = queue.Queue()
        labels, root = self.status_labels, self.install_root

        def work():
            try:
                for item in requirement_checks(root):
                    results.put(item)
            except Exception:  # a failed check must not block setup
                pass
            results.put(None)

        def show():
            if labels is not self.status_labels or not labels['python'].winfo_exists():
                return
            while not results.empty():
                item = results.get()
                if item is None:
                    for label in labels.values():
                        if label.cget('text') == 'Checking...':
                            label.configure(text='Checked during setup')
                    return
                key, words, kind = item
                if key == 'space':
                    self.show_space(*words)
                    continue
                labels[key].configure(text=words, fg={'ok': GREEN, 'todo': BLUE, 'missing': RED, 'note': MUTED}[kind])
            self.window.after(100, show)

        threading.Thread(target=work, daemon=True).start()
        self.window.after(100, show)

    def show_space(self, gpu, models):
        """Fill in what each missing item takes, and the totals."""
        missing = {key for key, label in self.status_labels.items()
                   if label.cget('text') in ('Will be installed', 'Will be updated')}
        self.need = dict(space_needed(missing, gpu, models), gpu=gpu)
        sizes = disk_sizes(gpu)
        for key, label in self.size_labels.items():  # installed things show their size too, in grey
            label.configure(text=gb(sizes[key]) if key in sizes else '-', fg=TEXT if key in self.need['rows'] else MUTED)
        for keys, label in self.group_totals:
            label.configure(text=gb(sum(sizes.get(key, 0) for key in keys)))
        self.grand_total.configure(text=gb(sum(sizes.values())))
        self.need_value.configure(text=gb(self.need['total']))
        self.need_note.configure(text='Only what is not installed yet')
        self.download_value.configure(text=gb(self.need['download']))
        self.download_note.configure(text='Over your internet connection')
        self.update_space()

    def update_space(self):
        try:
            free = setup.free_gb(self.install_root)
            system_free = setup.free_gb(setup.default_root())
        except OSError:
            self.space_label.configure(text='')
            self.space_warning.pack_forget()
            return
        problem = ''
        if self.need:
            if self.install_root.anchor.lower() == setup.default_root().anchor.lower():
                if free * 1024 < self.need['total'] + SPARE_MB:
                    problem = f"Not enough space: free up {gb(self.need['total'] + SPARE_MB - free * 1024)} more."
            elif free * 1024 < self.need['folder'] + SPARE_MB:
                problem = f"The install folder's drive needs {gb(self.need['folder'] + SPARE_MB)} free."
            elif system_free * 1024 < self.need['system'] + SPARE_MB:
                problem = f"The Windows drive also needs {gb(self.need['system'] + SPARE_MB)} free for tools."
        self.space_label.configure(text=f'{free:.0f} GB', fg=AMBER if problem else TEXT)
        short = problem.startswith(('Not enough', 'The '))
        self.drive_note.configure(text='Not enough space' if short else 'Enough space' if self.need else ' ',
                                  fg=AMBER if short else GREEN)
        blocked = [label.cget('text') for label in self.status_labels.values() if label.cget('fg') == RED]
        self.install_button.configure(state='disabled' if problem or blocked else 'normal')
        if not problem and blocked:
            problem = f'Fix this first: {blocked[0]}.'
            self.space_warning.configure(text=problem)
            self.space_warning.pack(anchor='w', pady=(6, 0))
        elif problem:
            self.space_warning.configure(text=problem)
            self.space_warning.pack(anchor='w', pady=(6, 0))
        else:
            self.space_warning.pack_forget()

    def choose_folder(self):
        chosen = filedialog.askdirectory(title='Choose the install folder', initialdir=str(self.install_root.parent))
        if chosen:
            self.install_root = Path(chosen) / 'BosesBantay' if any(Path(chosen).iterdir()) else Path(chosen)
            self.folder_var.set(str(self.install_root))
            self.update_space()

    # --------------------------------------------------------------- progress
    def progress_bar(self, page):
        self.bar = ttk.Progressbar(page, mode='determinate', maximum=100, style='Blue.Horizontal.TProgressbar')
        self.bar.pack(fill='x', pady=(6, 14))

    def step_weights(self):
        """Roughly how long each step takes, so the percentage moves at a believable pace."""
        need = self.need or {'rows': {}}
        tools = sum(SIZES[tool][0] for tool in TOOLS if tool in need['rows'])
        libraries = SIZES['libraries-gpu' if need.get('gpu') else 'libraries-cpu'][0] if 'packages' in need['rows'] else 0
        return (2, 3 + tools / 25, 3, 4 + libraries / 15, 0, 2)

    def begin(self):
        self.worker = SetupWorker(self.install_root, self.package, **dict(self.flags, skip_models=True))  # models come later
        self.weights = self.step_weights()
        page = self.new_page('Installing', 'Installing', 'This takes a few minutes. Keep this window open.')
        self.details_button, self.stop_button = self.buttons(('Show details', self.toggle_details), ('Cancel', self.on_cancel))
        self.status = tk.StringVar(value='Starting...')
        self.step_line = tk.StringVar(value='Preparing')
        head = tk.Frame(page, bg=WHITE)
        head.pack(fill='x')
        self.percent_label = tk.Label(head, text='0%', bg=WHITE, fg=BLUE, font=(SEMI, 20), padx=0)
        self.percent_label.pack(side='right')
        ttk.Label(head, textvariable=self.step_line, style='CardTitle.TLabel').pack(side='left')
        self.progress_bar(page)
        line = tk.Frame(page, bg=WHITE)
        line.pack(fill='x', pady=(0, 12))
        self.elapsed_label = tk.Label(line, text='', bg=WHITE, fg=MUTED, font=(FONT, 10), padx=0)
        self.elapsed_label.pack(side='right')
        tk.Label(line, textvariable=self.status, bg=WHITE, fg=MUTED, font=(FONT, 10), anchor='w', width=60,
                 padx=0).pack(side='left', fill='x', expand=True)  # one line: long tool output is cut, not wrapped
        self.steps_holder = tk.Frame(page, bg=WHITE)
        self.steps_holder.pack(fill='x')
        self.state_labels = []
        for number, name in enumerate(setup.STEPS, start=1):
            row = tk.Frame(self.steps_holder, bg=WHITE)
            row.pack(fill='x', pady=4)
            mark = kit.StepDot(row, number)
            mark.pack(side='left')
            words = tk.Frame(row, bg=WHITE)
            words.pack(side='left', padx=(12, 0))
            title = ttk.Label(words, text=name, style='Muted.TLabel')
            title.pack(anchor='w')
            tk.Label(words, text=STEP_DETAILS[number - 1], bg=WHITE, fg=MUTED, font=(FONT, 9), padx=0).pack(anchor='w')
            state = tk.Label(row, text='Waiting', bg=WHITE, fg=MUTED, font=(SEMI, 10), padx=0)
            state.pack(side='right')
            self.state_labels.append(state)
            self.step_widgets.append((mark, title))
            self.rule(self.steps_holder) if number < len(setup.STEPS) else None
        self.log = scrolledtext.ScrolledText(page, height=8, state='disabled', font=('Consolas', 10), wrap='word',
                                             bg=BG, relief='flat', borderwidth=0)
        self.details_open = False
        self.last_was_progress = False
        self.current_step, self.done_share, self.failure = 1, 0.0, ''
        self.started = time.monotonic()
        self.worker.start()
        self.poll()

    def set_progress(self, n, fraction):
        """Show how far step n is, and the whole setup. The percentage never goes backwards."""
        if not self.step_widgets or not 1 <= n <= len(self.weights):
            return
        fraction = min(max(fraction, 0), 1)
        share = (sum(self.weights[:n - 1]) + self.weights[n - 1] * fraction) / sum(self.weights)
        self.done_share = max(self.done_share, min(share, 0.99))
        self.bar['value'] = self.done_share * 100
        self.percent_label.configure(text=f'{int(self.done_share * 100)}%')
        if fraction:
            self.state_labels[n - 1].configure(text=f'{int(fraction * 100)}%', fg=BLUE)

    def toggle_details(self):
        self.details_open = not self.details_open
        if self.details_open:  # the log takes the place of the step list, so it always fits
            self.steps_holder.pack_forget()
            self.log.pack(fill='both', expand=True, pady=(0, 14))
            self.details_button.config(text='Hide details')
        else:
            self.log.pack_forget()
            self.steps_holder.pack(fill='x')
            self.details_button.config(text='Show details')

    def write_log(self, line, progress=False):
        self.log.config(state='normal')
        if progress and self.last_was_progress:
            self.log.delete('end-2l', 'end-1l')
        self.log.insert('end', line + '\n')
        self.log.see('end')
        self.log.config(state='disabled')
        self.last_was_progress = progress

    def set_step(self, n):
        total = len(setup.STEPS)
        if self.step_widgets:
            self.current_step = min(n, total)
            for index, state in enumerate(self.state_labels, start=1):
                words, color = ('Done', GREEN) if index < n else ('In progress', BLUE) if index == n else ('Waiting', MUTED)
                if index == 5 and getattr(self.worker, 'flags', {}).get('skip_models') and n > 5:
                    words, color = 'Later', MUTED
                state.configure(text=words, fg=color)
            self.set_progress(n, 0)
        if 1 <= n <= total:
            self.step_line.set(f'Step {n} of {total}: {setup.STEPS[n - 1]}')
        for index, (mark, title) in enumerate(self.step_widgets, start=1):
            state = 'done' if index < n else 'current' if index == n else 'waiting'
            mark.set(state)
            title.config(foreground=MUTED if state == 'waiting' else TEXT,
                         font=(SEMI if state == 'current' else FONT, 11))

    def poll(self):
        finished = None
        try:
            while True:
                kind, value = self.worker.events.get_nowait()
                if kind == 'say':
                    text = clean(value)
                    if text:
                        if text.startswith('Setup stopped:'):
                            self.failure = text[len('Setup stopped:'):].strip()
                        self.status.set(text)
                        self.write_log(text)
                        self.last_was_progress = False
                elif kind == 'detail':
                    text = clean(value)
                    if text:
                        self.status.set(text)
                        self.write_log(text, is_progress(text))
                elif kind == 'progress':
                    self.set_progress(*value)
                elif kind == 'step':
                    self.set_step(value)
                elif kind == 'ask':
                    self.show_enroll(value)
                elif kind == 'done':
                    finished = value
        except queue.Empty:
            pass
        if self.step_widgets:
            minutes, seconds = divmod(int(time.monotonic() - self.started), 60)
            self.elapsed_label.configure(text=f'{minutes}:{seconds:02d} elapsed')
        if finished is not None:
            self.show_done(finished == 0)
        else:
            self.window.after(150, self.poll)

    def on_cancel(self):
        if messagebox.askyesno('Cancel setup', 'Stop the setup? You can run it again later and it will continue where it left off.'):
            self.worker.stop()
            self.status.set('Stopping...')
            self.stop_button.config(state='disabled')

    def on_close(self):
        if self.worker is not None and self.worker.running():
            self.on_cancel()
        else:
            self.window.destroy()

    # ----------------------------------------------------------------- enroll
    def show_enroll(self, error):
        page = self.new_page('Approve', 'Approve this computer', 'Enter the one-time code from your administrator.')
        self.buttons(('Skip for now', lambda: self.finish_enrollment(None)), ('Enroll', self.submit_enrollment, True))
        if error:
            self.text(page, error, fg=RED, bold=True, pady=(0, 10))
        self.code_var = tk.StringVar()
        self.name_var = tk.StringVar(value=platform.node())
        for words, variable in (('Enrollment code', self.code_var), ('Computer name', self.name_var)):
            self.text(page, words, bold=True)
            ttk.Entry(page, textvariable=variable, width=44).pack(anchor='w', pady=(6, 14))
        self.text(page, 'Web Admin > Services > Computers > Add computer. The code works for 15 minutes.', fg=MUTED)

    def submit_enrollment(self):
        code, name = self.code_var.get().strip(), self.name_var.get().strip() or platform.node()
        if not code:
            messagebox.showinfo('Enrollment code', 'Type the code, or choose Skip for now.')
            return
        self.finish_enrollment((code, name))

    def finish_enrollment(self, value):
        self.worker.answer(value)
        self.rebuild_progress_after_enroll()

    def rebuild_progress_after_enroll(self):
        page = self.new_page('Installing', 'Finishing')
        self.status = tk.StringVar(value='Finishing...')
        self.step_line = tk.StringVar(value='')
        ttk.Label(page, textvariable=self.status, style='Muted.TLabel', wraplength=620).pack(anchor='w')
        self.progress_bar(page)
        self.bar['value'] = 99
        self.log = scrolledtext.ScrolledText(page, height=1)  # keeps write_log safe; never shown
        self.last_was_progress = False
        self.stop_button = kit.Button(page)  # never shown

    # ------------------------------------------------------------------- done
    def show_done(self, ok):
        if ok:
            page = self.new_page('Done', 'Setup complete', finished=True)
            self.buttons(('Close', self.window.destroy), ('Open now', self.open_app, True))
            self.text(page, 'Boses Bantay Services is opening.', size=12)
            self.text(page, 'You can also open it from the "Boses Bantay Services" shortcut on your desktop. '
                            'Next, open Models and install the AI models.', fg=MUTED, pady=(6, 0))
            self.window.after(1500, self.open_app)
        else:
            page = self.new_page('Installing', 'Setup did not finish')
            self.buttons(('Close', self.window.destroy), ('Open log folder', self.open_log_folder),
                         ('Copy details', self.copy_details),
                         ('Try again', self.show_welcome, True))
            self.text(page, self.failure or self.status.get(), fg=RED, bold=True)
            self.text(page, f'Stopped during: {setup.STEPS[self.current_step - 1]}.', pady=(10, 0))
            self.text(page, 'Nothing is lost. Choose Try again and finished steps are skipped.', fg=MUTED, pady=(4, 0))

    def open_app(self):
        if getattr(self, 'opened', False):
            return
        self.opened = True
        try:
            setup.launch_services_app(self.install_root)
        except (OSError, ValueError) as error:
            self.opened = False
            messagebox.showinfo('Open the app', f'Open the "Boses Bantay Services" shortcut on your desktop.\n({error})')
            return
        self.window.destroy()

    def copy_details(self):
        """Puts the error and the end of the setup log on the clipboard, ready to paste in a message."""
        self.window.clipboard_clear()
        self.window.clipboard_append(error_report(self.failure or self.status.get(), self.install_root))
        messagebox.showinfo('Copy details', 'Copied. Paste it into a message to the person helping you.')

    def open_log_folder(self):
        folder = self.install_root / '.private'
        try:
            os.startfile(str(folder if folder.exists() else self.install_root))
        except (AttributeError, OSError):
            pass

    def run(self):
        self.window.mainloop()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=setup.default_root())
    parser.add_argument('--package', type=Path, default=setup.HERE)
    parser.add_argument('--skip-models', action='store_true')
    parser.add_argument('--skip-tools', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--setup', action='store_true', help='show the setup even if this computer is already set up')
    args, _ = parser.parse_known_args(argv)
    if not args.dry_run and startup_action(args.root, args.package, args.setup) == 'app':
        setup.launch_services_app(args.root)  # already installed: just open the Services App
        return 0
    Installer(args.root, args.package, skip_models=args.skip_models, skip_tools=args.skip_tools,
              dry_run=args.dry_run).run()
    return 0


def report_startup_error():
    text = traceback.format_exc()
    target = Path(os.environ.get('TEMP', '.')) / 'BosesBantay-setup-error.txt'
    try:
        target.write_text(text, encoding='utf-8')
    except OSError:
        pass
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, f'The setup window could not start.\n\nDetails were saved to:\n{target}',
                                         'Boses Bantay setup', 0x10)
    except Exception:
        pass


if __name__ == '__main__':
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        report_startup_error()
        sys.exit(1)
