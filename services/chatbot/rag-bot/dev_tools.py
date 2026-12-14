"""TEMPORARY, development only: a "Dev" tab that runs the Web Admin and the Expo app.

The tab appears only where the source folders exist (a repo checkout, or a
dev-tools.json beside this file). To remove it: delete this file.
"""
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox

from expo_connection import expo_connection, qr_png
import guides
from service_controller import normalized
from shared_config import PROJECT
import ui_kit as kit

HERE = Path(__file__).resolve().parent
PORTS = {'web': (5173,), 'expo': (8081, 8082)}
TITLES = {'web': 'Web Admin', 'expo': 'Expo app'}
guides.GUIDES['page:Dev'] = guides.guide('Dev', '', 'Runs the Web Admin and the phone app while developing.',
                                         'Press Start. For the phone app, scan the code with Expo Go.')


def folders():
    """{'expo': Path, 'web': Path, 'env': Path} for what exists here, else None."""
    try:
        named = json.loads((HERE / 'dev-tools.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        named = {}
    expo = Path(named.get('expo') or PROJECT)
    web = Path(named.get('web') or expo.parent / 'BosesBantay-Web-Admin')
    found = {'env': Path(named.get('env') or expo.parent / '.env')}
    if (expo / 'node_modules/expo/bin/cli').is_file():
        found['expo'] = expo
    if (web / 'node_modules/vite/bin/vite.js').is_file():
        found['web'] = web
    return found if len(found) > 1 else None


def markers(key, folder):
    if key == 'web':
        return (normalized(folder / 'node_modules/vite/bin/vite.js'),)
    return (normalized(folder / 'node_modules/expo/bin/cli'), normalized(folder / 'node_modules/@expo/cli'))


def processes(key, folder, snapshot):
    """Only node processes running from this folder, and their children."""
    listed = snapshot.get('processes') or []
    wanted = markers(key, folder)
    found = {p['pid']: p for p in listed
             if (p.get('name') or '').casefold() == 'node.exe' and p.get('started')
             and any(mark in normalized(p.get('command')) for mark in wanted)}
    grew = bool(found)
    while grew:
        grew = False
        for p in listed:
            if p.get('parent') in found and p['pid'] not in found and p.get('started') and p.get('command') \
                    and p['started'] >= found[p['parent']]['started']:
                found[p['pid']] = p
                grew = True
    return list(found.values())


def inspect(key, folder, snapshot):
    """(state, processes, listening ports): 'stopped', 'starting', 'running' or 'busy'."""
    mine = processes(key, folder, snapshot)
    ids = {p['pid'] for p in mine}
    ports = {p['port'] for p in snapshot.get('ports', []) if p['pid'] in ids and p['port'] in PORTS[key]}
    if mine:
        return ('running' if ports else 'starting'), mine, ports
    taken = any(p['port'] == PORTS[key][0] for p in snapshot.get('ports', []))
    return ('busy' if taken else 'stopped'), [], ports


def start(key, found, private, mode='lan'):
    node = shutil.which('node')
    if not node:
        raise RuntimeError('Node.js is not installed or is missing from PATH.')
    folder, env = found[key], os.environ.copy()
    if key == 'web':
        arguments = [node, str(folder / 'node_modules/vite/bin/vite.js'), '--port', '5173', '--strictPort', '--open', 'false']
        if found['env'].is_file():
            env['BOSES_BANTAY_ENV_FILE'] = str(found['env'])
    else:
        arguments = [node, str(folder / 'node_modules/expo/bin/cli'), 'start', f'--{mode}', '--port', '8081', '--max-workers', '2']
        for name in ('EXPO_PUBLIC_RAG_API_URL', 'EXPO_PUBLIC_RAG_API_KEY', 'REACT_NATIVE_PACKAGER_HOSTNAME', 'EXPO_PACKAGER_PROXY_URL'):
            env.pop(name, None)
    private.mkdir(parents=True, exist_ok=True)
    with (private / f'control-{key}.log').open('ab') as log:
        subprocess.Popen(arguments, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         creationflags=subprocess.CREATE_NO_WINDOW)


class DevPage:
    def __init__(self, parent, window, controller, found):
        self.window, self.controller, self.found = window, controller, found
        self.mode, self.state, self.busy, self.looking, self.shown_url = 'lan', {}, set(), False, ''
        self.parent, self.rows = parent, {}
        _, body = kit.panel(parent, 'Development', 'Temporary')
        for index, key in enumerate(k for k in ('web', 'expo') if k in found):
            if index:
                kit.divider(body)
            self._row(body, key)
        self.phone = tk.Frame(body, bg=kit.WHITE)  # shown once Expo gives a link
        kit.divider(self.phone)
        self.qr = tk.Label(self.phone, bg=kit.WHITE)
        self.qr.pack(pady=(12, 4))
        line = tk.Frame(self.phone, bg=kit.WHITE)
        line.pack(pady=(0, 14))
        self.link = tk.Label(line, text='', bg=kit.WHITE, fg=kit.MUTED, font=('Consolas', 11))
        self.link.pack(side='left', padx=(0, 12))
        kit.Button(line, 'Copy', self.copy, 'link').pack(side='left')
        self._tick()

    def _row(self, body, key):
        row = tk.Frame(body, bg=kit.WHITE)
        row.pack(fill='x', padx=kit.PAD, pady=12)
        tk.Label(row, text=TITLES[key], bg=kit.WHITE, fg=kit.TEXT, font=(kit.SEMI, 12)).pack(side='left')
        status = tk.Label(row, text='Checking...', bg=kit.WHITE, fg=kit.MUTED, font=(kit.FONT, 11))
        status.pack(side='left', padx=12)
        button = kit.Button(row, 'Start', lambda: self.toggle(key), width=84, height=28)
        button.pack(side='right')
        kit.Button(row, 'Log', lambda: self.open_log(key), 'link').pack(side='right', padx=8)
        extra = None
        if key == 'web':
            extra = kit.Button(row, 'Open', lambda: os.startfile('http://localhost:5173'), 'link')
        else:
            choice = kit.Segments(row, {'lan': 'LAN', 'tunnel': 'Tunnel'}, self.set_mode)
            choice.select('lan')
            choice.pack(side='right', padx=(0, 4))
        self.rows[key] = {'status': status, 'button': button, 'open': extra}

    def set_mode(self, mode):
        self.mode = mode
        self.rows['expo']['status'].configure(text='Stop and start to switch' if self.state.get('expo') in ('running', 'starting') else 'Stopped')

    def open_log(self, key):
        path = self.controller.private / f'control-{key}.log'
        if path.is_file():
            os.startfile(path)
        else:
            messagebox.showinfo('Log', 'Nothing has been logged yet.', parent=self.window)

    def copy(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(self.link.cget('text'))

    def toggle(self, key):
        if key in self.busy:
            return
        running = self.state.get(key) in ('running', 'starting')
        self.busy.add(key)
        self.rows[key]['button'].configure(state='disabled')
        self.rows[key]['status'].configure(text='Stopping...' if running else 'Starting...')
        mode = self.mode

        def run():
            error = None
            try:
                if running:
                    mine = processes(key, self.found[key], self.controller.snapshot())
                    if mine:
                        self.controller.stop_targets(mine, TITLES[key])
                else:
                    start(key, self.found, self.controller.private, mode)
            except Exception as problem:
                error = str(problem)
            self.window.after(0, lambda: done(error))

        def done(error):
            self.busy.discard(key)
            if error:
                messagebox.showerror(TITLES[key], error, parent=self.window)
            self.refresh()

        threading.Thread(target=run, daemon=True).start()

    def _tick(self):
        if self.parent.winfo_ismapped():
            self.refresh()
        self.window.after(4000, self._tick)

    def refresh(self):
        if self.looking:
            return
        self.looking = True

        def look():
            result, phone = {}, None
            try:
                snapshot = self.controller.snapshot()
                for key in self.rows:
                    state, _, ports = inspect(key, self.found[key], snapshot)
                    result[key] = state
                    if key == 'expo' and ports:
                        info = expo_connection(ports, self.found['expo'])
                        if info.get('ready'):
                            image = qr_png(info['url'], self.found['expo']) if info['url'] != self.shown_url else None
                            phone = (info['url'], image)
            except Exception:
                pass  # try again on the next tick; the Log link has the details
            self.window.after(0, lambda: self._show(result, phone))

        threading.Thread(target=look, daemon=True).start()

    def _show(self, result, phone):
        self.looking = False
        words = {'running': ('Running', kit.GREEN), 'starting': ('Starting...', kit.AMBER),
                 'stopped': ('Stopped', kit.MUTED), 'busy': ('Port in use', kit.RED)}
        for key, state in result.items():
            if key in self.busy:
                continue
            row = self.rows[key]
            self.state[key] = state
            text, color = words[state]
            row['status'].configure(text=text, fg=color)
            active = state in ('running', 'starting')
            row['button'].configure(text='Stop' if active else 'Start', state='disabled' if state == 'busy' else 'normal')
            if row['open']:
                if state == 'running':
                    row['open'].pack(side='right', padx=8)
                else:
                    row['open'].pack_forget()
        if phone:
            url, image = phone
            if image:
                picture = tk.PhotoImage(data=base64.b64encode(image).decode('ascii'))
                factor = max(1, picture.width() // 200)
                picture = picture.subsample(factor)
                self.qr.configure(image=picture)
                self.qr.image, self.shown_url = picture, url
            self.link.configure(text=url)
            self.phone.pack(fill='x')
        elif 'expo' in result:
            self.phone.pack_forget()
            self.shown_url = ''
