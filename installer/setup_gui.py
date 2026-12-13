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


NAVY, ACCENT, ACCENT_DARK = '#16324F', '#2563EB', '#1D4ED8'
WHITE, TEXT, MUTED, LINE, OK, BAD = '#FFFFFF', '#1F2937', '#6B7280', '#E5E7EB', '#15803D', '#B91C1C'
FONT = 'Segoe UI'


class Installer:
    def __init__(self, root, package, **flags):
        self.install_root = Path(root)
        self.package, self.flags = package, flags
        self.worker = None
        self.step_widgets = []
        self.window = tk.Tk()
        self.window.title('Boses Bantay host setup')
        self.window.configure(bg=WHITE)
        self.window.minsize(640, 560)
        self.center(680, 600)
        self.window.protocol('WM_DELETE_WINDOW', self.on_close)
        self.style()
        # fixed header band, the same on every screen
        header = tk.Frame(self.window, bg=NAVY)
        header.pack(fill='x')
        self.title_var, self.sub_var = tk.StringVar(), tk.StringVar()
        tk.Label(header, textvariable=self.title_var, bg=NAVY, fg=WHITE, anchor='w',
                 font=(FONT, 19, 'bold')).pack(fill='x', padx=28, pady=(22, 2))
        tk.Label(header, textvariable=self.sub_var, bg=NAVY, fg='#BFD0E6', anchor='w', justify='left',
                 wraplength=600, font=(FONT, 10)).pack(fill='x', padx=28, pady=(0, 20))
        tk.Frame(self.window, bg=ACCENT, height=3).pack(fill='x')
        self.body = ttk.Frame(self.window, style='Body.TFrame')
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
            look = ttk.Style()
            look.theme_use('clam')  # the one built-in theme that allows custom colours everywhere
            look.configure('Body.TFrame', background=WHITE)
            look.configure('Body.TLabel', background=WHITE, foreground=TEXT, font=(FONT, 10))
            look.configure('Muted.TLabel', background=WHITE, foreground=MUTED, font=(FONT, 9))
            look.configure('Error.TLabel', background=WHITE, foreground=BAD, font=(FONT, 10, 'bold'))
            look.configure('Big.TLabel', background=WHITE, foreground=TEXT, font=(FONT, 11, 'bold'))
            look.configure('TEntry', fieldbackground=WHITE, bordercolor=LINE, padding=6)
            look.configure('TButton', font=(FONT, 10), padding=(16, 8), background='#F3F4F6', foreground=TEXT,
                           bordercolor=LINE, focuscolor=WHITE)
            look.map('TButton', background=[('active', '#E5E7EB'), ('disabled', '#F9FAFB')])
            look.configure('Primary.TButton', font=(FONT, 10, 'bold'), padding=(26, 9), background=ACCENT,
                           foreground=WHITE, bordercolor=ACCENT)
            look.map('Primary.TButton', background=[('active', ACCENT_DARK), ('disabled', '#93B4F5')],
                     foreground=[('disabled', WHITE)])
            look.configure('Accent.Horizontal.TProgressbar', troughcolor='#E5E7EB', background=ACCENT,
                           bordercolor='#E5E7EB', lightcolor=ACCENT, darkcolor=ACCENT, thickness=10)
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- helpers
    def new_page(self, title, subtitle=''):
        self.title_var.set(title)
        self.sub_var.set(subtitle)
        self.step_widgets = []
        if self.page is not None:
            self.page.destroy()
        self.page = ttk.Frame(self.body, style='Body.TFrame')
        self.page.pack(fill='both', expand=True)
        return self.page

    def label(self, page, text='', style='Body.TLabel', **options):
        widget = ttk.Label(page, text=text, style=style, wraplength=600, justify='left', **options)
        widget.pack(anchor='w', padx=28, pady=(8, 0))
        return widget

    def buttons(self, page, *items):
        """items = (label, command, primary?) from left to right; they sit at the bottom right."""
        tk.Frame(page, bg=LINE, height=1).pack(side='bottom', fill='x')
        bar = ttk.Frame(page, style='Body.TFrame')
        bar.pack(side='bottom', fill='x', padx=28, pady=16)
        made = []
        for label, command, *primary in reversed(items):
            button = ttk.Button(bar, text=label, command=command, style='Primary.TButton' if primary and primary[0] else 'TButton')
            button.pack(side='right', padx=(10, 0))
            made.append(button)
        return list(reversed(made))

    def fact(self, page, symbol, title, text):
        row = ttk.Frame(page, style='Body.TFrame')
        row.pack(fill='x', padx=28, pady=(14, 0))
        ttk.Label(row, text=symbol, style='Big.TLabel', width=3).pack(side='left', anchor='n')
        column = ttk.Frame(row, style='Body.TFrame')
        column.pack(side='left', fill='x', expand=True)
        ttk.Label(column, text=title, style='Big.TLabel').pack(anchor='w')
        ttk.Label(column, text=text, style='Muted.TLabel', wraplength=540, justify='left').pack(anchor='w')

    # ---------------------------------------------------------------- welcome
    def show_welcome(self):
        page = self.new_page('Set up this computer as a host',
                             'Installs everything the Boses Bantay Services App needs, then adds a shortcut to your desktop.')
        self.fact(page, '\u25CF', 'Everything stays in one folder', 'Nothing else on this computer is changed or reused.')
        self.fact(page, '\u25CF', 'The first install downloads the AI models', 'Several GB, so it can take a while. You need an internet connection.')
        self.fact(page, '\u25CF', 'Windows may ask for permission', 'Choose Yes. Leave this window open until it says "All set".')
        box = ttk.Frame(page, style='Body.TFrame')
        box.pack(fill='x', padx=28, pady=(26, 0))
        ttk.Label(box, text='Install folder', style='Big.TLabel').pack(anchor='w')
        row = ttk.Frame(box, style='Body.TFrame')
        row.pack(fill='x', pady=(6, 0))
        self.folder_var = tk.StringVar(value=str(self.install_root))
        ttk.Entry(row, textvariable=self.folder_var, state='readonly').pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Change...', command=self.choose_folder).pack(side='left', padx=(10, 0))
        self.buttons(page, ('Cancel', self.window.destroy), ('Install', self.begin, True))

    def choose_folder(self):
        chosen = filedialog.askdirectory(title='Choose the install folder', initialdir=str(self.install_root.parent))
        if chosen:
            self.install_root = Path(chosen) / 'BosesBantay' if any(Path(chosen).iterdir()) else Path(chosen)
            self.folder_var.set(str(self.install_root))

    # --------------------------------------------------------------- progress
    def begin(self):
        self.worker = SetupWorker(self.install_root, self.package, **self.flags)
        page = self.new_page('Installing', 'This can take a while the first time. You can leave it running.')
        self.status = tk.StringVar(value='Starting...')
        self.step_line = tk.StringVar(value='')
        ttk.Label(page, textvariable=self.step_line, style='Big.TLabel').pack(anchor='w', padx=28, pady=(18, 0))
        ttk.Label(page, textvariable=self.status, style='Muted.TLabel', wraplength=600, justify='left').pack(anchor='w', padx=28, pady=(2, 0))
        self.bar = ttk.Progressbar(page, mode='indeterminate', style='Accent.Horizontal.TProgressbar')
        self.bar.pack(fill='x', padx=28, pady=(14, 8))
        self.bar.start(15)
        grid = ttk.Frame(page, style='Body.TFrame')
        grid.pack(fill='x', padx=28, pady=(6, 0))
        for row, name in enumerate(setup.STEPS):
            mark = ttk.Label(grid, text='\u25CB', style='Muted.TLabel', width=3)
            mark.grid(row=row, column=0, sticky='w', pady=3)
            title = ttk.Label(grid, text=name, style='Muted.TLabel')
            title.grid(row=row, column=1, sticky='w')
            self.step_widgets.append((mark, title))
        self.details_open = False
        self.details_button = ttk.Button(page, text='Show details', command=self.toggle_details)
        self.details_button.pack(anchor='w', padx=28, pady=(14, 0))
        self.log = scrolledtext.ScrolledText(page, height=8, state='disabled', font=('Consolas', 9), wrap='word',
                                             bg='#F9FAFB', relief='flat', borderwidth=1)
        self.last_was_progress = False
        self.stop_button = self.buttons(page, ('Cancel', self.on_cancel))[0]
        self.worker.start()
        self.poll()

    def toggle_details(self):
        self.details_open = not self.details_open
        if self.details_open:
            self.log.pack(fill='both', expand=True, padx=28, pady=8)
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
                mark.config(text='\u2713', foreground=OK)
                title.config(foreground=TEXT, font=(FONT, 9))
            elif index == n:
                mark.config(text='\u25B6', foreground=ACCENT)
                title.config(foreground=ACCENT, font=(FONT, 9, 'bold'))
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
        page = self.new_page('Approve this computer',
                             'Only staff-approved computers can host. Ask a System Administrator for a one-time code.')
        self.label(page, 'In the Web Admin go to Services > Computers > Add computer and copy the code. '
                         'It works for 15 minutes.', 'Muted.TLabel')
        if error:
            self.label(page, error, 'Error.TLabel')
        form = ttk.Frame(page, style='Body.TFrame')
        form.pack(fill='x', padx=28, pady=(20, 0))
        ttk.Label(form, text='Enrollment code', style='Big.TLabel').grid(row=0, column=0, sticky='w')
        self.code_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.code_var, width=40).grid(row=1, column=0, sticky='w', pady=(4, 14))
        ttk.Label(form, text='Name for this computer', style='Big.TLabel').grid(row=2, column=0, sticky='w')
        self.name_var = tk.StringVar(value=platform.node())
        ttk.Entry(form, textvariable=self.name_var, width=40).grid(row=3, column=0, sticky='w', pady=(4, 0))
        self.label(page, 'You can also skip this and enroll later in the app (Setup > This computer).', 'Muted.TLabel')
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
        page = self.new_page('Finishing', 'Almost done.')
        self.status = tk.StringVar(value='Finishing...')
        self.step_line = tk.StringVar(value='')
        ttk.Label(page, textvariable=self.status, style='Body.TLabel', wraplength=600, justify='left').pack(anchor='w', padx=28, pady=(20, 0))
        self.bar = ttk.Progressbar(page, mode='indeterminate', style='Accent.Horizontal.TProgressbar')
        self.bar.pack(fill='x', padx=28, pady=14)
        self.bar.start(15)
        self.log = scrolledtext.ScrolledText(page, height=1)  # keeps write_log safe; never shown
        self.last_was_progress = False
        self.stop_button = ttk.Button(page)  # never shown

    # ------------------------------------------------------------------- done
    def show_done(self, ok):
        if ok:
            page = self.new_page('All set', 'This computer is ready to host.')
            ttk.Label(page, text='\u2713', foreground=OK, background=WHITE, font=(FONT, 54, 'bold')).pack(pady=(26, 0))
            self.label(page, 'Open "Boses Bantay Services" (it is also on your desktop), then press Start all.', 'Body.TLabel')
            self.buttons(page, ('Close', self.window.destroy), ('Open Boses Bantay Services', self.open_app, True))
        else:
            page = self.new_page('Setup did not finish', 'Nothing is lost. Run setup again and finished steps are skipped.')
            self.label(page, self.status.get(), 'Error.TLabel')
            self.buttons(page, ('Close', self.window.destroy), ('Open log folder', self.open_log_folder),
                         ('Try again', self.show_welcome, True))

    def open_app(self):
        project = self.install_root / 'boses-bantay-mobile'
        launcher = project / 'Boses Bantay Controls.cmd'
        try:
            os.startfile(str(launcher), cwd=str(project))  # Windows only
        except (AttributeError, OSError) as error:
            messagebox.showinfo('Open the app', f'Open the "Boses Bantay Services" shortcut on your desktop.\n({error})')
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
    args, _ = parser.parse_known_args(argv)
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
