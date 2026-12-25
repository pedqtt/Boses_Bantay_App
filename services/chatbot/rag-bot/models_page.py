"""The "Models" page: one tab per feature, with install, use and delete on each model."""
import shutil
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import model_manager as models
import model_worker as worker
import ui_kit as kit
from shared_config import shared_env_path

TABS = {'chatbot': 'Chatbot', 'voice': 'Voice reports', 'assistant': 'Report assistant'}
COLUMN_WIDTHS = (0, 108, 130, 124)  # model, size, status, actions
CHAT_NOTES = {'gemma4:e4b': 'Default, tested', 'gemma4:e2b': 'Uses less memory', 'qwen3:8b': 'Alibaba, medium', 'qwen3:4b': 'Alibaba, small', 'gemma3:4b': 'Google, compact',
              'llama3.2:3b': 'Meta, lightweight', 'phi4-mini': 'Microsoft, lightweight',
              'qwen2.5:3b-instruct-q4_K_M': 'For low-spec computers'}
SPEECH_NOTES = {'tiny': 'Fastest, lowest accuracy', 'base': 'Very light', 'small': 'For computers without NVIDIA',
                'medium': 'Balanced', 'large-v3': 'Highest accuracy'}


class ModelsPage:
    def __init__(self, parent, window, controller):
        self.window, self.controller = window, controller
        self.installed, self.active, self.speech, self.services = None, {}, {}, {}
        self.loading, self.job, self.cancel = False, None, threading.Event()
        self.custom = tk.StringVar()
        self.feature, self.filter = 'chatbot', 'all'
        self.started_ollama, self.footer_text = False, ''
        self.expanded = False
        self.free = 0
        self.busy_key, self.busy_word, self.busy_text, self.row_pill = None, '', '', None
        self.busy_name, self.queued = '', set()  # queued: every model in the running download
        self.add_button, self.drawn = None, None
        self.result, self.result_job = None, None  # (words, colour, retry) after a task
        self.downloading, self.follow_job = False, None  # a download runs in its own process
        self.custom.trace_add('write', lambda *_: self._check_custom())
        self._build(parent)
        self.window.after(300, self.resume)

    # ------------------------------------------------------------------ layout
    def _build(self, parent):
        top = tk.Frame(parent, bg=kit.BG)
        top.pack(fill='x', pady=(0, kit.GAP))
        self.tabs = kit.Segments(top, TABS, self.open_feature)
        self.tabs.pack(side='left')

        self.progress_card = tk.Frame(parent, bg=kit.BG)
        _, body = kit.panel(self.progress_card)
        line = tk.Frame(body, bg=kit.WHITE)
        line.pack(fill='x', padx=kit.PAD, pady=(12, 8))
        kit.Button(line, 'Cancel', self.stop_current, 'quiet', height=26).pack(side='right')
        self.progress_label = tk.Label(line, text='', bg=kit.WHITE, fg=kit.TEXT, font=(kit.SEMI, 12))
        self.progress_label.pack(side='left')
        self.progress_detail = tk.Label(line, text='', bg=kit.WHITE, fg=kit.MUTED, font=(kit.FONT, 11))
        self.progress_detail.pack(side='left', padx=12)
        self.progress = ttk.Progressbar(body, style='Blue.Horizontal.TProgressbar', maximum=1.0)
        self.progress.pack(fill='x', padx=kit.PAD, pady=(0, 14))

        self.tables = tk.Frame(parent, bg=kit.BG)
        self.tables.pack(fill='x')
        tk.Label(self.tables, text='Reading models...', bg=kit.BG, fg=kit.MUTED, font=(kit.FONT, 11)).pack(anchor='w')

    def open_feature(self, key):
        self.feature = key
        self.tabs.select(key)
        if self.active:
            self._draw()

    def set_filter(self, value):
        self.filter = value
        self._draw()

    def _missing(self):
        """(kind, name, GB) of every required model that is not on this computer."""
        missing = []
        if self.installed is not None:
            for role in ('embedding', 'chat'):
                name = self.active[role]
                if not self._has(name):
                    missing.append(('language', name, models.size_of(name) or 0))
        speech = self.active['speech']
        if not self.speech.get(speech):
            missing.append(('speech', speech, models.size_of(speech) or 0))
        return missing

    def _notice(self):
        """One line, shown only when something needs doing."""
        if self.downloading:  # the progress card says it; nothing to press meanwhile
            return
        missing = self._missing()
        if missing:
            text = f'Required: {", ".join(name for _, name, _ in missing)} ({sum(g for *_, g in missing):.1f} GB)'
            action, command = 'Install required', self.install_needed
        elif self.installed is None:
            text, action, command = 'Ollama is stopped.', 'Start Ollama', self.start_ollama
        else:
            return
        _, body = kit.panel(self.view)
        line = tk.Frame(body, bg=kit.WHITE)
        line.pack(fill='x', padx=kit.PAD, pady=10)
        tk.Label(line, text=text, bg=kit.WHITE, fg=kit.TEXT, font=(kit.SEMI, 12)).pack(side='left')
        button = kit.Button(line, action, command, 'primary', width=128, height=30)
        button.pack(side='right')
        if self.job:
            button.configure(state='disabled')

    def _section(self, title, tag, guide, about=''):
        """A panel listing models; returns the frame its rows go in."""
        head, body = kit.panel(self.view, title, tag, guide)
        tk.Label(head, text=about, bg=kit.HEAD, fg=kit.MUTED, font=(kit.FONT, 11)).pack(side='right')
        table = tk.Frame(body, bg=kit.WHITE)
        table.pack(fill='x')
        table.columnconfigure(0, weight=1)
        for column, width in enumerate(COLUMN_WIDTHS):
            table.columnconfigure(column, minsize=width)
        table.rows = table.hidden = 0
        self.sections.append(table)
        return table

    def toggle_choices(self):
        self.expanded = not self.expanded
        self._draw()

    def _has(self, name):
        return any(models.same_model(name, m['name']) for m in self.installed or [])

    def _row(self, table, name, detail, size, installed, used, install=None, use=None, delete=None, unknown=False,
             key=None):
        """One model. unknown = Ollama is stopped, so whether it is installed cannot be told.
        delete=None means the model is in use and cannot be removed."""
        busy = self.job is not None and key == self.busy_key
        queued = self.downloading and not busy and key in self.queued
        if not installed and not used and not busy and not queued:  # other choices stay folded away until asked for
            table.hidden += 1
            if not self.expanded:
                return
        row = table.rows * 2
        table.rows += 1
        if row:  # a divider between rows, none under the last
            tk.Frame(table, bg=kit.LINE, height=1).grid(row=row - 1, column=0, columnspan=4, sticky='ew',padx=kit.PAD)
        names = tk.Frame(table, bg=kit.WHITE)
        names.grid(row=row, column=0, sticky='w', padx=(kit.PAD, 0), pady=7)
        tk.Label(names, text=name, bg=kit.WHITE, fg=kit.TEXT, font=(kit.SEMI, 12)).pack(anchor='w')
        tk.Label(names, text=detail, bg=kit.WHITE, fg=kit.MUTED, font=(kit.FONT, 10)).pack(anchor='w')
        tk.Label(table, text=size, bg=kit.WHITE, fg=kit.MUTED, font=(kit.FONT, 11)).grid(row=row, column=1)
        status = ('Unknown', kit.MUTED) if unknown else ('Active', kit.GREEN) if used and installed else \
                 ('Installed', kit.MUTED) if installed else ('Missing', kit.AMBER) if used else ('Not installed', kit.FAINT)
        if busy:
            status = (self.busy_text or self.busy_word, kit.BLUE)
        elif queued:
            status = ('Queued', kit.BLUE)
        pill = kit.pill(table, *status)
        pill.grid(row=row, column=2)
        actions = tk.Frame(table, bg=kit.WHITE)
        actions.grid(row=row, column=3)
        if busy:  # progress and Cancel stay on the model being worked on
            self.row_pill = pill
            if self.busy_word == 'Installing':
                kit.Button(actions, 'Cancel', self.stop_current).pack()
            return
        if unknown or queued:  # already on its way: nothing to press
            return
        choices = [('Use', use, False) if installed and not used else None,
                   ('Delete', delete, True) if installed and delete else None,
                   ('Install', install, False) if not installed else None]
        choices = [choice for choice in choices if choice]
        if choices:  # one menu per row; rows with nothing to do stay empty
            menu = kit.MenuButton(actions, choices)
            menu.model = name
            menu.pack()
            if self.job:
                menu.set_enabled(False)

    def _language_row(self, table, role, name, detail, switchable=True):
        """A row for an Ollama model in the given role."""
        match = next((m for m in self.installed or [] if models.same_model(m['name'], name)), None)
        estimate = models.size_of(name)
        size = f'{match["size"] / 1e9:.1f} GB' if match else (f'{estimate} GB' if estimate else '')
        protected = self._in_use(name)
        self._row(table, name, detail, size, bool(match), models.same_model(name, self.active[role]),
                  install=lambda: self.install(name), use=(lambda: self.use(role, name)) if switchable else None,
                  delete=None if protected else lambda: self.delete(match['name']), unknown=self.installed is None,
                  key=name)

    def _in_use(self, name):
        """True for a model the chatbot needs right now."""
        return bool({'chat', 'embedding'} & set(models.roles_of(name, self.active)))

    def _draw(self):
        old = self.tables.winfo_children()
        self.view = tk.Frame(self.tables, bg=kit.BG)  # built unseen, then swapped in: no flicker
        self.row_pill = None
        active, installed = self.active, self.installed or []
        self._result_line()
        self._notice()
        self.sections = []
        getattr(self, '_draw_' + self.feature)(active, installed)
        for table in self.sections:
            kit.column_lines(table, (1, 2, 3))
        hidden = sum(table.hidden for table in self.sections)
        label = 'Hide other choices' if self.expanded else f'Show other choices ({hidden})' if hidden else 'Add another model'
        kit.Button(self.view, label, self.toggle_choices, 'link').pack(anchor='w', pady=(0, kit.GAP))
        tk.Label(self.view, text=self.footer_text, bg=kit.BG, fg=kit.FAINT, font=(kit.FONT, 11)).pack(anchor='w', pady=(0, 4))
        for child in old:
            child.destroy()
        self.view.pack(fill='x')
        if self.job:  # amount, speed and time left stay at the top
            self.progress_card.pack(fill='x', padx=(0, 6), before=self.tables)

    def _result_line(self):
        """What happened to the last task, with a way to try it again."""
        if not self.result or self.job:
            return
        words, colour, retry = self.result
        _, body = kit.panel(self.view)
        line = tk.Frame(body, bg=kit.WHITE)
        line.pack(fill='x', padx=kit.PAD, pady=8)
        if retry:
            kit.Button(line, 'Dismiss', self.clear_result, 'link').pack(side='right')
            kit.Button(line, 'Try again', retry, height=28).pack(side='right', padx=8)
        tk.Label(line, text=words, bg=kit.WHITE, fg=colour, font=(kit.SEMI, 11), anchor='w', justify='left',
                 wraplength=520).pack(side='left', fill='x')

    def clear_result(self):
        self.result = None
        if self.result_job:
            self.window.after_cancel(self.result_job)
            self.result_job = None
        if self.active and not self.job:
            self._draw()

    def _draw_chatbot(self, active, installed):
        table = self._section('Search model', 'Required', 'search', 'Finds passages in documents')
        self._language_row(table, 'embedding', active['embedding'], 'Fixed', switchable=False)
        names = [n for n, _, _ in models.CHAT_CATALOG]
        names += [m['name'] for m in installed if not any(models.same_model(m['name'], n)
                                                          for n in names + [active['embedding']])]
        if not any(models.same_model(active['chat'], n) for n in names):
            names.insert(0, active['chat'])
        table = self._section('Answer model', 'Selectable', 'answer', 'Writes chat replies')
        for name in sorted(names, key=lambda n: (not models.same_model(n, active['chat']), not self._has(n))):
            note = next((t for n, t in CHAT_NOTES.items() if models.same_model(n, name)), 'Added manually')
            self._language_row(table, 'chat', name, note)
        if self.expanded:
            self._add_model(table)

    def _draw_voice(self, active, installed):
        table = self._section('Speech model', 'Selectable', 'speech', 'Transcribes voice reports')
        for size, gigabytes, _ in sorted(models.SPEECH_CATALOG,
                                         key=lambda item: (item[0] != active['speech'], not self.speech.get(item[0]))):
            self._row(table, size, SPEECH_NOTES.get(size, ''), f'{gigabytes} GB', bool(self.speech.get(size)),
                      size == active['speech'], install=lambda s=size: self.install_speech(s),
                      use=lambda s=size: self.use('speech', s),
                      delete=None if size == active['speech'] else lambda s=size: self.delete_speech(s),
                      key='speech:' + size)

    def _draw_assistant(self, active, installed):
        table = self._section('Helper model', 'Optional', 'helper', 'Not yet used by the mobile app')
        helpers = [m['name'] for m in installed if not models.same_model(m['name'], active['embedding'])]
        if not any(models.same_model(active['helper'], n) for n in helpers):
            helpers.insert(0, active['helper'])
        for name in helpers:
            self._language_row(table, 'helper', name, 'Shared with chatbot')
        if self.expanded:
            self._add_model(table)

    def _add_model(self, table):
        """The last line of a panel: install a model by name."""
        box = table.master
        tk.Frame(box, bg=kit.LINE, height=1).pack(fill='x')
        add = tk.Frame(box, bg=kit.WHITE)
        add.pack(fill='x', padx=kit.PAD, pady=12)
        tk.Label(add, text='Add another model', bg=kit.WHITE, fg=kit.MUTED, font=(kit.FONT, 11)).pack(side='left')
        entry = ttk.Entry(add, textvariable=self.custom, width=28)
        entry.pack(side='left', padx=12)
        entry.bind('<Return>', lambda _e: self.install_custom())
        self.add_button = kit.Button(add, 'Install', self.install_custom, height=28)
        self.add_button.pack(side='left')
        self._check_custom()

    def _check_custom(self):
        """Install stays off until the typed name is a usable one."""
        if self.add_button and self.add_button.winfo_exists():
            ready = not self.job and models.valid_name(self.custom.get().strip())
            self.add_button.configure(state='normal' if ready else 'disabled')

    # ------------------------------------------------------------------- state
    def host(self):
        return (self.controller.settings().get('OLLAMA_HOST') or 'http://127.0.0.1:11434').rstrip('/')

    def refresh(self):
        if self.loading:
            return
        self.loading = True

        def load():
            try:
                settings = self.controller.settings()
                hub = models.speech_hub(settings)
                installed = models.list_models(self.host())
                speech = {size: models.speech_installed(hub, size) for size in models.SPEECH_SIZES}
                snapshot = self.controller.snapshot()
                running = {s.id: self.controller.status(s, snapshot)['running'] for s in self.controller.services()}
                folder = hub
                while not folder.exists() and folder != folder.parent:
                    folder = folder.parent
                free = shutil.disk_usage(folder).free / 1e9
                result = (installed, models.active_models(settings), speech, running, free, None)
            except Exception as error:
                result = (None, {}, {}, {}, 0, str(error))
            self.window.after(0, lambda: self._show(*result))

        threading.Thread(target=load, daemon=True).start()

    def _show(self, installed, active, speech, services, free, error):
        self.loading = False
        if error:
            for child in self.tables.winfo_children():
                child.destroy()
            tk.Label(self.tables, text='Models could not be read: ' + error, bg=kit.BG, fg=kit.RED,
                     font=(kit.FONT, 12)).pack(anchor='w', pady=12)
            return
        self.installed, self.active, self.speech, self.services = installed, active, speech, services
        self.free = free
        used = sum(m['size'] for m in installed or []) / 1e9 + sum(models.size_of(s) for s, here in speech.items() if here)
        count = len(installed or []) + sum(speech.values())
        self.footer_text = f'{count} installed  ·  {used:.1f} GB used  ·  {free:.0f} GB free'
        seen = (installed, active, speech, self.footer_text)
        if seen != self.drawn:  # nothing new: leave the screen alone
            self.drawn = seen
            self._draw()
        # The list of language models comes from Ollama, so start it once if it is stopped.
        if installed is None and not self.started_ollama and not self.job:
            self.started_ollama = True
            self.start_ollama()

    # ----------------------------------------------------------------- actions
    # --------------------------------------------------------------- downloads
    def stop_current(self):
        if self.downloading:
            worker.request_cancel(self.controller.private)
            self.progress_detail.configure(text='Stopping...')
        else:
            self.cancel.set()

    def _download(self, items):
        """Start a download that carries on even if the app is closed. Never a second one."""
        if self.job:
            return
        if not worker.start_job(self.controller.private, items):
            self.result = ('A download is already running.', kit.AMBER, None)
        self._follow()

    def resume(self):
        """On opening the app: show a download still running, or pick up one that was cut off."""
        state = worker.status(self.controller.private)
        if state.get('state') == 'interrupted':
            state['state'] = 'error'
            items = state.get('items', [])[state.get('index', 0):]
            worker.write_state(self.controller.private, state)
            worker.start_job(self.controller.private, items)
            self._follow()
        elif state.get('state'):
            self._follow()

    def on_download(self, words):
        """Replaced by the app, to show the download on the Home page as well."""

    def current_download(self):
        """'Downloading qwen3:4b 48%' for other pages, or ''."""
        if not self.downloading:
            return ''
        return f'Downloading {self.busy_name} {self.busy_text.split()[-1] if self.busy_text else ""}'.strip()

    def _follow(self):
        """Show the worker's progress until it ends."""
        if self.follow_job:
            self.window.after_cancel(self.follow_job)
            self.follow_job = None
        state = worker.status(self.controller.private)
        if not state.get('state'):
            if self.downloading:  # caught the file while it was being rewritten; look again
                self.follow_job = self.window.after(500, self._follow)
            return
        items = state.get('items') or [['language', '']]
        kind, name = items[min(state.get('index', 0), len(items) - 1)]
        self.queued = ({('speech:' if each == 'speech' else '') + model for each, model in items}
                       if state['state'] == 'running' else set())
        if state['state'] == 'running':
            title = f'Installing {name}' + (f'  ({state.get("index", 0) + 1} of {len(items)})' if len(items) > 1 else '')
            key = ('speech:' if kind == 'speech' else '') + name
            changed = not self.downloading or key != self.busy_key
            self.downloading, self.job, self.busy_name = True, title, name
            self.busy_key, self.busy_word = key, 'Installing'
            fraction = state.get('fraction')
            self.busy_text = '' if fraction is None else f'Installing {fraction:.0%}'
            self.progress_label.configure(text=title)
            detail = state.get('detail', '')
            self.progress_detail.configure(text=detail if fraction is None else f'{fraction:.0%}  \u00b7  {detail}')
            if fraction is None:
                if str(self.progress.cget('mode')) != 'indeterminate':
                    self.progress.configure(mode='indeterminate')
                self.progress.start(12)
            else:
                self.progress.stop()
                self.progress.configure(mode='determinate', value=fraction)
            self.progress_card.pack(fill='x', padx=(0, 6), before=self.tables)
            if changed and self.active:
                self._draw()
            elif self.row_pill and self.row_pill.winfo_exists() and self.busy_text:
                self.row_pill.configure(text=self.busy_text)
            self.on_download(f'Downloading {name}' + ('' if fraction is None else f'  \u00b7  {fraction:.0%}'))
            self.follow_job = self.window.after(500, self._follow)
            return
        self.downloading, self.job, self.busy_key = False, None, None
        self.progress.stop()
        self.progress_card.pack_forget()
        names = ', '.join(item for _, item in items)
        if state['state'] == 'done':
            self.result = ('\u2713  Installed ' + names, kit.GREEN, None)
            self.result_job = self.window.after(8000, self.clear_result)
        else:
            self.result = (state.get('message') or 'The download stopped.',
                           kit.AMBER if state['state'] == 'cancelled' else kit.RED, lambda: self._download(items))
        worker.dismiss(self.controller.private)
        if self.active:
            self._draw()
        self.refresh()

    def _run(self, label, task, done=None, key=None, word=''):
        """One model task at a time, on a background thread, with progress and a result line."""
        if self.job:
            return
        if self.result_job:
            self.window.after_cancel(self.result_job)
            self.result_job = None
        self.result, self.job = None, label
        self.busy_key, self.busy_word, self.busy_text = key, word, ''
        self.cancel.clear()
        self.progress_label.configure(text=label)
        self.progress_detail.configure(text='Preparing...')
        self.progress_card.pack(fill='x', padx=(0, 6), before=self.tables)
        self.progress.configure(mode='indeterminate')
        self.progress.start(12)
        if self.active:  # redraw so the other actions are disabled while this one runs
            self._draw()

        def run():
            try:
                task()
                error = None
            except Exception as problem:
                error = str(problem)
            self.window.after(0, lambda: finish(error))

        def finish(error):
            self.job = self.busy_key = None
            self.progress.stop()
            self.progress_card.pack_forget()
            again = lambda: self._run(label, task, done, key, word)
            if error:
                self.result = (error, kit.AMBER if self.cancel.is_set() else kit.RED, again)
            else:
                words = label
                for doing, did in (('Installing', 'Installed'), ('Deleting', 'Deleted'),
                                   ('Switching to', 'Switched to'), ('Starting Ollama', 'Ollama started')):
                    words = words.replace(doing, did, 1)
                self.result = ('\u2713  ' + words, kit.GREEN, None)
                self.result_job = self.window.after(8000, self.clear_result)
            if self.active:
                self._draw()
            elif error:
                messagebox.showerror('Models', error, parent=self.window)
            if not error and done:
                done()
            self.refresh()

        threading.Thread(target=run, daemon=True).start()

    def _service(self, service_id):
        service = next(s for s in self.controller.services() if s.id == service_id)
        return self.controller.status(service, self.controller.snapshot())['running']

    def _ensure_ollama(self):
        """Language models are installed and deleted through Ollama; start it if needed."""
        if models.list_models(self.host()) is not None:
            return
        self.controller.start('ollama')
        for _ in range(40):
            if models.list_models(self.host()) is not None:
                return
            if self.cancel.wait(1):
                raise models.ModelError('Cancelled.')
        raise models.ModelError('Ollama did not start. See Logs for details.')

    def start_ollama(self):
        self._run('Starting Ollama', self._ensure_ollama)

    def install_custom(self):
        name = self.custom.get().strip()
        if not models.valid_name(name):
            messagebox.showinfo('Models', 'Enter a model name, for example gemma3:4b.', parent=self.window)
            return
        self.install(name)
        self.custom.set('')

    def _room_for(self, gigabytes):
        """Refuse a download that would not fit, before it starts."""
        if not gigabytes or not self.free or gigabytes + 1 <= self.free:
            return True
        messagebox.showinfo('Models', f'Not enough disk space: this needs about {gigabytes:.1f} GB and '
                            f'{self.free:.1f} GB is free. Delete an unused model first.', parent=self.window)
        return False

    def install(self, name):
        if not self.job and not self._has(name) and self._room_for(models.size_of(name)):
            self._download([('language', name)])

    def install_needed(self):
        missing = self._missing()
        if not self.job and missing and self._room_for(sum(gigabytes for *_, gigabytes in missing)):
            self._download([(kind, name) for kind, name, _ in missing])

    def delete(self, name):
        """Only offered for models nothing needs; checked again here."""
        if self._in_use(name):
            return
        host, active = self.host(), dict(self.active)

        def task():
            self._ensure_ollama()
            models.delete_model(host, name, active, force=True)
        self._run(f'Deleting {name}', task, key=name, word='Removing')

    def install_speech(self, size):
        if not self.job and not self.speech.get(size) and self._room_for(models.size_of(size)):
            self._download([('speech', size)])

    def delete_speech(self, size):
        if size == self.active['speech']:
            return
        settings, active = self.controller.settings(), dict(self.active)
        self._run(f'Deleting speech model {size}',
                  lambda: models.delete_speech(models.speech_hub(settings), size, active),
                  key='speech:' + size, word='Removing')

    def use(self, role, name):
        """Switch a feature to an installed model and restart its service. One click: it is easy to switch back."""
        service_id = 'botv2' if role == 'chat' else 'whisper'
        previous = self.active[role]

        def apply(value):
            models.save_setting(shared_env_path(), models.ROLE_SETTINGS[role], value)
            if self._service(service_id):
                self.controller.stop(service_id)
                self.controller.start(service_id)

        def task():
            try:
                apply(name)
                self.active = dict(self.active, **{role: name})  # show it as Active straight away
            except Exception:
                apply(previous)  # never leave a half-finished switch behind
                raise
        self._run(f'Switching to {name}', task, key='speech:' + name if role == 'speech' else name, word='Switching')
