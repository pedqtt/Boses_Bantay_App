"""Boses Bantay host setup, as a guided window (Windows 10/11, standard library only).

Same setup as setup_host.py, shown as a normal installer: Welcome > Progress > Enroll > Done.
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
import subprocess
import sys
import threading
import traceback
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk
except ImportError:  # the window needs tkinter; the tests only need the logic below
    tk = filedialog = messagebox = scrolledtext = ttk = None

import setup_host as setup

ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')


def clean(line):
    """A line of tool output without colour codes and edge spaces."""
    return ANSI.sub('', str(line)).strip()


def is_progress(line):
    """Download/progress lines repeat many times a second; the log keeps only the latest."""
    return bool(re.search(r'\d+(\.\d+)?\s*%|[█▒░]|\d+(\.\d+)?\s*[KMG]B\s*/', line))


class SetupWorker:
    """Runs setup_host.run_setup on a background thread and reports through a queue:
    ('say', text) ('detail', text) ('step', n) ('ask', error) ('done', exit_code)."""

    def __init__(self, root, package, skip_models=False, skip_tools=False, dry_run=False):
        self.root, self.package = Path(root), Path(package)
        self.flags = dict(skip_models=skip_models, skip_tools=skip_tools, dry_run=dry_run)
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
                step=lambda n: put(('step', n)), enrollment=self._enrollment, **self.flags)
        except Exception as error:  # never leave the window waiting forever
            put(('say', f'\nSetup stopped: {error}'))
            code = 1
        put(('done', code))


# The same palette and fonts as the Services App (services/chatbot/rag-bot/desktop_controls.py)
BG, WHITE, TEXT, MUTED, BLUE = '#f3f6fa', '#ffffff', '#263c54', '#71849a', '#214b9a'
GREEN, AMBER, RED, LINE = '#2f7650', '#9a6b1c', '#9b5045', '#dce5ef'
FONT, SEMI = 'Segoe UI', 'Segoe UI Semibold'
NAV = ('Welcome', 'Installing', 'Approve', 'Done')
LOW_SPACE_GB = 20


def startup_action(root, package, force_setup=False):
    """'app' when this computer is already set up with this very package, else 'setup'."""
    if force_setup or not setup.is_installed(root):
        return 'setup'
    version = setup.package_version(package)
    if version and setup.installed_version(root) != version:
        return 'setup'  # a newer setup package: run it again; finished steps are skipped
    return 'app'


class Installer:
    def __init__(self, root, package, **flags):
        self.install_root = Path(root)
        self.package, self.flags = package, flags
        self.worker = None
        self.step_widgets = []
        self.window = tk.Tk()
        self.window.title('BosesBantay Services App')
        self.window.configure(bg=BG)
        self.window.minsize(860, 640)
        self.center(920, 700)
        self.window.protocol('WM_DELETE_WINDOW', self.on_close)
        self.style()
        # header: same as the Services App
        header = tk.Frame(self.window, bg=WHITE, highlightbackground=LINE, highlightthickness=1)
        header.pack(fill='x')
        identity = tk.Frame(header, bg=WHITE)
        identity.pack(side='left', padx=24, pady=17)
        ttk.Label(identity, text='BosesBantay Services', style='Title.TLabel').pack(anchor='w')
        ttk.Label(identity, text='Set up this computer to host the Services App.', style='Sub.TLabel').pack(anchor='w', pady=(3, 0))
        self.badge = tk.Label(header, text='Ready to install', bg='#f2f5f9', fg=MUTED, font=(SEMI, 10), padx=12, pady=7)
        self.badge.pack(side='right', padx=22)
        # navigation strip showing where you are
        navigation = tk.Frame(self.window, bg=WHITE, highlightbackground=LINE, highlightthickness=1)
        navigation.pack(fill='x')
        self.nav = {}
        for name in NAV:
            label = tk.Label(navigation, text=name, bg=WHITE, fg=MUTED, font=(SEMI, 10), padx=20, pady=11)
            label.pack(side='left', padx=(14 if not self.nav else 0, 0), pady=4)
            self.nav[name] = label
        self.body = ttk.Frame(self.window, padding=(18, 14, 18, 14))
        self.body.pack(fill='both', expand=True)
        self.page = None
        self.show_welcome()

    # ---------------------------------------------------------------- look
    def center(self, width, height):
        try:
            x = (self.window.winfo_screenwidth() - width) // 2
            y = max((self.window.winfo_screenheight() - height) // 3, 0)
            self.window.geometry(f'{width}x{height}+{x}+{y}')
        except Exception:
            self.window.geometry(f'{width}x{height}')

    def style(self):
        try:
            look = ttk.Style(self.window)
            look.theme_use('clam')
            look.configure('TFrame', background=BG)
            look.configure('Card.TFrame', background=WHITE)
            look.configure('TLabel', background=BG, foreground=TEXT, font=(FONT, 10))
            look.configure('Title.TLabel', background=WHITE, foreground=TEXT, font=(SEMI, 20))
            look.configure('Sub.TLabel', background=WHITE, foreground=MUTED, font=(FONT, 9))
            look.configure('Heading.TLabel', background=WHITE, foreground=TEXT, font=(SEMI, 15))
            look.configure('CardTitle.TLabel', background=WHITE, foreground=TEXT, font=(SEMI, 11))
            look.configure('Muted.TLabel', background=WHITE, foreground=MUTED, font=(FONT, 9))
            look.configure('Body.TLabel', background=WHITE, foreground=TEXT, font=(FONT, 10))
            look.configure('Warn.TLabel', background=WHITE, foreground=AMBER, font=(SEMI, 9))
            look.configure('Error.TLabel', background=WHITE, foreground=RED, font=(SEMI, 10))
            look.configure('TButton', font=(SEMI, 9), padding=(12, 8))
            look.configure('Primary.TButton', background=BLUE, foreground=WHITE)
            look.map('Primary.TButton', background=[('active', '#173b80'), ('disabled', '#a8b6c8')],
                     foreground=[('disabled', '#f1f4f8')])
            look.configure('TEntry', fieldbackground=WHITE, padding=6)
            look.configure('Blue.Horizontal.TProgressbar', troughcolor='#e8eef5', background=BLUE,
                           bordercolor='#e8eef5', lightcolor=BLUE, darkcolor=BLUE)
        except tk.TclError:
            pass

    def set_nav(self, name):
        for label, widget in self.nav.items():
            active = label == name
            widget.configure(bg='#eaf1fb' if active else WHITE, fg=BLUE if active else MUTED)

    def set_badge(self, text, fg=MUTED, bg='#f2f5f9'):
        self.badge.configure(text=text, fg=fg, bg=bg)

    # ---------------------------------------------------------------- helpers
    def new_page(self, nav, badge=None):
        self.set_nav(nav)
        if badge:
            self.set_badge(*badge)
        self.step_widgets = []
        if self.page is not None:
            self.page.destroy()
        self.page = ttk.Frame(self.body)
        self.page.pack(fill='both', expand=True)
        return self.page

    def card(self, page, expand=False):
        card = tk.Frame(page, bg=WHITE, highlightbackground=LINE, highlightthickness=1)
        card.pack(fill='both' if expand else 'x', expand=expand, pady=(0, 12))
        return card

    def label(self, parent, text='', style='Body.TLabel', pady=(8, 0), **options):
        widget = ttk.Label(parent, text=text, style=style, wraplength=780, justify='left', **options)
        widget.pack(anchor='w', padx=22, pady=pady)
        return widget

    def buttons(self, page, *items):
        """items = (label, command, primary?) left to right, at the bottom right."""
        bar = ttk.Frame(page)
        bar.pack(side='bottom', fill='x', pady=(4, 0))
        made = []
        for label, command, *primary in reversed(items):
            button = ttk.Button(bar, text=label, command=command, style='Primary.TButton' if primary and primary[0] else 'TButton')
            button.pack(side='right', padx=(7, 0))
            made.append(button)
        return list(reversed(made))

    def fact(self, parent, title, text):
        row = tk.Frame(parent, bg=WHITE)
        row.pack(fill='x', padx=22, pady=(12, 0))
        tk.Label(row, text='\u25CF', bg=WHITE, fg=BLUE, font=(FONT, 9)).pack(side='left', anchor='n', padx=(0, 10), pady=(3, 0))
        column = tk.Frame(row, bg=WHITE)
        column.pack(side='left', fill='x', expand=True)
        ttk.Label(column, text=title, style='CardTitle.TLabel').pack(anchor='w')
        ttk.Label(column, text=text, style='Muted.TLabel', wraplength=740, justify='left').pack(anchor='w')

    # ---------------------------------------------------------------- welcome
    def show_welcome(self):
        page = self.new_page('Welcome', ('Ready to install', MUTED, '#f2f5f9'))
        card = self.card(page)
        self.label(card, 'Set up this computer as a host', 'Heading.TLabel', pady=(20, 0))
        self.label(card, 'This installs everything the Services App needs, then opens it for you. '
                         'A "Boses Bantay Services" shortcut is added to your desktop.', 'Muted.TLabel', pady=(4, 0))
        self.fact(card, 'Everything stays in one folder', 'Nothing else on this computer is changed or reused.')
        self.fact(card, 'The first install downloads the AI models', 'Several GB, so it can take a while. You need an internet connection.')
        self.fact(card, 'Windows may ask for permission', 'Choose Yes, and leave this window open until it says "All set".')
        self.label(card, 'Install folder', 'CardTitle.TLabel', pady=(22, 0))
        row = tk.Frame(card, bg=WHITE)
        row.pack(fill='x', padx=22, pady=(6, 0))
        self.folder_var = tk.StringVar(value=str(self.install_root))
        ttk.Entry(row, textvariable=self.folder_var, state='readonly').pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Change...', command=self.choose_folder).pack(side='left', padx=(8, 0))
        self.space_label = ttk.Label(card, text='', style='Muted.TLabel', wraplength=780, justify='left')
        self.space_label.pack(anchor='w', padx=22, pady=(8, 20))
        self.update_space()
        self.buttons(page, ('Cancel', self.window.destroy), ('Install', self.begin, True))

    def update_space(self):
        try:
            free = setup.free_gb(self.install_root)
        except OSError:
            self.space_label.configure(text='')
            return
        if free < LOW_SPACE_GB:
            self.space_label.configure(style='Warn.TLabel', text=f'Only {free:.0f} GB free on this drive. The install needs roughly {LOW_SPACE_GB} GB. '
                                                                   'Choose a folder on another drive with Change... if you can.')
        else:
            self.space_label.configure(style='Muted.TLabel', text=f'{free:.0f} GB free on this drive.')

    def choose_folder(self):
        chosen = filedialog.askdirectory(title='Choose the install folder', initialdir=str(self.install_root.parent))
        if chosen:
            self.install_root = Path(chosen) / 'BosesBantay' if any(Path(chosen).iterdir()) else Path(chosen)
            self.folder_var.set(str(self.install_root))
            self.update_space()

    # --------------------------------------------------------------- progress
    def begin(self):
        self.worker = SetupWorker(self.install_root, self.package, **self.flags)
        page = self.new_page('Installing', ('Installing\u2026', AMBER, '#f9f1e3'))
        card = self.card(page, expand=True)
        self.label(card, 'Installing', 'Heading.TLabel', pady=(20, 0))
        self.status = tk.StringVar(value='Starting...')
        self.step_line = tk.StringVar(value='')
        self.label(card, textvariable=self.step_line, style='CardTitle.TLabel', pady=(10, 0))
        self.label(card, textvariable=self.status, style='Muted.TLabel', pady=(2, 0))
        self.bar = ttk.Progressbar(card, mode='indeterminate', style='Blue.Horizontal.TProgressbar')
        self.bar.pack(fill='x', padx=22, pady=(14, 10))
        self.bar.start(15)
        grid = tk.Frame(card, bg=WHITE)
        grid.pack(fill='x', padx=22)
        for row, name in enumerate(setup.STEPS):
            mark = ttk.Label(grid, text='\u25CB', style='Muted.TLabel', width=3)
            mark.grid(row=row, column=0, sticky='w', pady=3)
            title = ttk.Label(grid, text=name, style='Muted.TLabel')
            title.grid(row=row, column=1, sticky='w')
            self.step_widgets.append((mark, title))
        self.details_open = False
        self.details_button = ttk.Button(card, text='Show details', command=self.toggle_details)
        self.details_button.pack(anchor='w', padx=22, pady=(14, 0))
        self.log_holder = card
        self.log = scrolledtext.ScrolledText(card, height=8, state='disabled', font=('Consolas', 9), wrap='word',
                                             bg='#f8fafc', relief='flat', borderwidth=1)
        self.last_was_progress = False
        self.stop_button = self.buttons(page, ('Cancel', self.on_cancel))[0]
        self.worker.start()
        self.poll()

    def toggle_details(self):
        self.details_open = not self.details_open
        if self.details_open:
            self.log.pack(fill='both', expand=True, padx=22, pady=(8, 16))
            self.details_button.config(text='Hide details')
        else:
            self.log.pack_forget()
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
        if 1 <= n <= total:
            self.step_line.set(f'Step {n} of {total}: {setup.STEPS[n - 1]}')
        for index, (mark, title) in enumerate(self.step_widgets, start=1):
            if index < n:
                mark.config(text='\u2713', foreground=GREEN)
                title.config(foreground=TEXT, font=(FONT, 9))
            elif index == n:
                mark.config(text='\u25B6', foreground=BLUE)
                title.config(foreground=BLUE, font=(SEMI, 9))
            else:
                mark.config(text='\u25CB', foreground=MUTED)
                title.config(foreground=MUTED, font=(FONT, 9))

    def poll(self):
        finished = None
        try:
            while True:
                kind, value = self.worker.events.get_nowait()
                if kind == 'say':
                    text = clean(value)
                    if text:
                        self.status.set(text)
                        self.write_log(text)
                        self.last_was_progress = False
                elif kind == 'detail':
                    text = clean(value)
                    if text:
                        self.status.set(text)
                        self.write_log(text, is_progress(text))
                elif kind == 'step':
                    self.set_step(value)
                elif kind == 'ask':
                    self.show_enroll(value)
                elif kind == 'done':
                    finished = value
        except queue.Empty:
            pass
        if finished is not None:
            self.bar.stop()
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
        self.bar.stop()
        page = self.new_page('Approve', ('Needs approval', AMBER, '#f9f1e3'))
        card = self.card(page)
        self.label(card, 'Approve this computer', 'Heading.TLabel', pady=(20, 0))
        self.label(card, 'Only staff-approved computers can host. In the Web Admin go to Services > Computers > Add computer '
                         'and copy the one-time code. It works for 15 minutes.', 'Muted.TLabel', pady=(4, 0))
        if error:
            self.label(card, error, 'Error.TLabel', pady=(10, 0))
        form = tk.Frame(card, bg=WHITE)
        form.pack(fill='x', padx=22, pady=(18, 0))
        ttk.Label(form, text='Enrollment code', style='CardTitle.TLabel').grid(row=0, column=0, sticky='w')
        self.code_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.code_var, width=34).grid(row=1, column=0, sticky='w', pady=(4, 14))
        ttk.Label(form, text='Name for this computer', style='CardTitle.TLabel').grid(row=2, column=0, sticky='w')
        self.name_var = tk.StringVar(value=platform.node())
        ttk.Entry(form, textvariable=self.name_var, width=34).grid(row=3, column=0, sticky='w', pady=(4, 0))
        self.label(card, 'You can also skip this and enroll later in the app (Setup > This computer).', 'Muted.TLabel', pady=(14, 20))
        self.buttons(page, ('Skip for now', lambda: self.finish_enrollment(None)), ('Enroll', self.submit_enrollment, True))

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
        page = self.new_page('Installing', ('Finishing\u2026', AMBER, '#f9f1e3'))
        card = self.card(page, expand=True)
        self.label(card, 'Finishing', 'Heading.TLabel', pady=(20, 0))
        self.status = tk.StringVar(value='Finishing...')
        self.step_line = tk.StringVar(value='')
        self.label(card, textvariable=self.status, style='Muted.TLabel', pady=(6, 0))
        self.bar = ttk.Progressbar(card, mode='indeterminate', style='Blue.Horizontal.TProgressbar')
        self.bar.pack(fill='x', padx=22, pady=14)
        self.bar.start(15)
        self.log = scrolledtext.ScrolledText(card, height=1)  # keeps write_log safe; never shown
        self.last_was_progress = False
        self.stop_button = ttk.Button(card)  # never shown

    # ------------------------------------------------------------------- done
    def show_done(self, ok):
        if ok:
            page = self.new_page('Done', ('All set', GREEN, '#e6f2ec'))
            card = self.card(page, expand=True)
            tk.Label(card, text='\u2713', bg=WHITE, fg=GREEN, font=(SEMI, 48)).pack(pady=(40, 0))
            self.label(card, 'All set', 'Heading.TLabel', pady=(6, 0))
            self.label(card, 'Opening BosesBantay Services... You can also open it any time from the '
                             '"Boses Bantay Services" shortcut on your desktop.', 'Muted.TLabel', pady=(6, 0))
            self.buttons(page, ('Close', self.window.destroy), ('Open now', self.open_app, True))
            self.window.after(1500, self.open_app)
        else:
            page = self.new_page('Done', ('Needs attention', RED, '#f5e8e5'))
            card = self.card(page, expand=True)
            self.label(card, 'Setup did not finish', 'Heading.TLabel', pady=(20, 0))
            self.label(card, self.status.get(), 'Error.TLabel', pady=(8, 0))
            self.label(card, 'Nothing is lost. Run setup again and finished steps are skipped.', 'Muted.TLabel', pady=(8, 20))
            self.buttons(page, ('Close', self.window.destroy), ('Open log folder', self.open_log_folder),
                         ('Try again', self.show_welcome, True))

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
