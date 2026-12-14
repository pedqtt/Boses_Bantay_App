"""Local Windows service controls with project/path and PID-reuse checks."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from urllib.parse import urlparse

from dotenv import set_key

from shared_config import load_runtime_config, shared_env_path
from start_all import BACKEND, PROJECT, read_url, voice_settings
from dashboard_logs import DashboardLogs
from expo_connection import expo_connection, qr_png
import node_agent
import pool_tunnel
from datetime import datetime, timezone, timedelta


SNAPSHOT_SCRIPT = r'''
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
$processes = @(Get-CimInstance Win32_Process | ForEach-Object {
  [pscustomobject]@{pid=[int]$_.ProcessId; parent=[int]$_.ParentProcessId; name=$_.Name;
    executable=$_.ExecutablePath; command=$_.CommandLine;
    started=$(if ($_.CreationDate) {$_.CreationDate.ToUniversalTime().ToString('o')} else {''})}
})
$ports = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
  [pscustomobject]@{port=[int]$_.LocalPort; pid=[int]$_.OwningProcess}
})
@{processes=$processes; ports=$ports} | ConvertTo-Json -Depth 4 -Compress
'''

STOP_SCRIPT = r'''
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
$targets = ConvertFrom-Json $env:BB_CONTROL_TARGETS
$results = @(foreach ($target in $targets) {
  $current = Get-CimInstance Win32_Process -Filter "ProcessId=$($target.pid)" -ErrorAction SilentlyContinue
  if (-not $current) { continue }
  $stamp = $current.CreationDate.ToUniversalTime().ToString('o')
  if ($stamp -cne $target.started -or $current.CommandLine -cne $target.command -or $current.ExecutablePath -cne $target.executable) {
    [pscustomobject]@{pid=$target.pid; stopped=$false}; continue
  }
  Stop-Process -Id $target.pid -Force -ErrorAction Stop
  [pscustomobject]@{pid=$target.pid; stopped=$true}
})
ConvertTo-Json -InputObject $results -Compress
'''


def normalized(value):
    return str(value or '').replace('\\','/').casefold()


@dataclass(frozen=True)
class Service:
    id: str
    title: str
    description: str
    port: int
    health: str


class ServiceController:
    def __init__(self):
        self.lock = threading.RLock()
        self.private = BACKEND / '.private'
        self.private.mkdir(exist_ok=True)
        self._ngrok_binary_checked=False
        self._ngrok_binary_path=None
        # Phase 3: approved computers share one public address (Ngrok pooling).
        self.pool=pool_tunnel.PoolSupervisor(join=lambda:self.start('ngrok',by_supervisor=True),
                                             leave=lambda:self.stop('ngrok',by_user=False),
                                             is_joined=self.ngrok_running)

    def settings(self):
        return load_runtime_config()

    def services(self):
        env = self.settings()
        voice = urlparse(env.get('VOICE_UPSTREAM_URL') or 'http://127.0.0.1:8000')
        ollama = urlparse(env.get('OLLAMA_HOST') or 'http://localhost:11434')
        return [
            Service('expo','Expo','Mobile app development server',8081,'http://127.0.0.1:8081/status'),
            Service('api','Chatbot API','Chat and voice gateway for the mobile app',8503,'http://127.0.0.1:8503/health'),
            Service('ngrok','Ngrok tunnel','Public HTTPS access to this laptop gateway',4040,'http://127.0.0.1:4040/api/tunnels'),
            Service('whisper','Whisper','Audio transcription worker',voice.port or 8000,'http://127.0.0.1:'+str(voice.port or 8000)+'/health'),
            Service('ollama','Ollama','Local AI models for chat and report helpers',ollama.port or 11434,(env.get('OLLAMA_HOST') or 'http://localhost:11434').rstrip('/')+'/api/tags'),
        ]

    def ngrok_binary(self):
        if self._ngrok_binary_checked:
            return self._ngrok_binary_path
        self._ngrok_binary_checked=True
        candidates=[]
        local=Path(os.environ.get('LOCALAPPDATA',''))
        programs=Path(os.environ.get('PROGRAMFILES','C:/Program Files'))
        home=Path(os.environ.get('USERPROFILE',''))

        # Resolve the actual executable from the registered MSIX package.
        # PATH may point to a zero-byte WindowsApps execution alias instead.
        powershell=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
        command="$pkg=Get-AppxPackage -Name 'ngrok.ngrok' | Sort-Object Version -Descending | Select-Object -First 1; if ($pkg) { Join-Path $pkg.InstallLocation 'ngrok.exe' }"
        try:
            result=subprocess.run([str(powershell),'-NoProfile','-NonInteractive','-Command',command],
                capture_output=True,text=True,encoding='utf-8-sig',timeout=8,
                creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode==0 and result.stdout.strip():
                candidates.append(Path(result.stdout.strip().splitlines()[-1]))
        except (OSError,subprocess.SubprocessError):
            pass

        found=shutil.which('ngrok')
        candidates.extend(sorted((local/'Microsoft/WinGet/Packages').glob('Ngrok.Ngrok_*/ngrok.exe')))  # winget, before PATH refreshes
        candidates.extend([
            local/'Microsoft/WinGet/Links/ngrok.exe',
            local/'Programs/ngrok/ngrok.exe',
            programs/'ngrok/ngrok.exe',
            home/'scoop/apps/ngrok/current/ngrok.exe',
        ])
        if found:candidates.append(Path(found))
        seen=set()
        for candidate in candidates:
            try:
                key=str(candidate).casefold()
                if key in seen:continue
                seen.add(key)
                if candidate.is_file() and candidate.stat().st_size>1024:
                    self._ngrok_binary_path=candidate.resolve()
                    return self._ngrok_binary_path
            except OSError:
                pass
        return None

    def ngrok_config(self):
        local=Path(os.environ.get('LOCALAPPDATA',''))
        home=Path(os.environ.get('USERPROFILE',''))
        candidates=[local/'ngrok/ngrok.yml',home/'.config/ngrok/ngrok.yml',Path(os.environ.get('APPDATA',''))/'ngrok/ngrok.yml']
        return next((path for path in candidates if path.is_file()),None)

    def ngrok_authenticated(self):
        if os.environ.get('NGROK_AUTHTOKEN'):return True
        path=self.ngrok_config()
        if not path:return False
        try:return bool(re.search(r'^\s*authtoken\s*:\s*[^\s#]+',path.read_text(encoding='utf-8-sig'),re.M|re.I))
        except OSError:return False

    def ngrok_public_url(self):
        body=read_url('http://127.0.0.1:4040/api/tunnels')
        if not body:return ''
        try:
            tunnels=json.loads(body).get('tunnels',[])
            for tunnel in tunnels:
                address=str((tunnel.get('config') or {}).get('addr') or '')
                public=str(tunnel.get('public_url') or '').rstrip('/')
                if address.endswith(':8503') and public.startswith('https://'):
                    return public
            return ''
        except (ValueError,AttributeError):return ''

    def ngrok_running(self):
        service=next(s for s in self.services() if s.id=='ngrok')
        return bool(self.status(service,self.snapshot())['running'])

    def pooled_ngrok(self,executable):
        """Pooled ngrok command for an enrolled computer, or None when not enrolled."""
        try:
            agent=node_agent.NodeAgent.from_config()
            if not agent.enrolled:return None
            bootstrap=agent.bootstrap()
            return pool_tunnel.pooled_command(executable,bootstrap,self.private/'ngrok-agent.log',self.ngrok_authenticated())
        except (node_agent.NodeError,pool_tunnel.PoolError) as error:
            raise RuntimeError(str(error)) from None

    def pool_update(self,health):
        """Called with each heartbeat: join or leave the shared address. Returns the pool state."""
        try:
            if not node_agent.NodeAgent.from_config().enrolled:return 'not-enrolled'
        except node_agent.NodeError:return 'not-enrolled'
        return self.pool.update(health)

    def save_ngrok_endpoint(self,url):
        env_file=shared_env_path()
        set_key(str(env_file),'BB_MOBILE_API_URL',url)
        set_key(str(env_file),'BB_WHISPER_API_URL',url)
        return url

    def setup_checks(self):
        env=self.settings();checks=[]
        def add(name,ready,detail):checks.append({'name':name,'ready':bool(ready),'detail':detail})
        if (PROJECT/'package.json').is_file():  # developer copy only; hosts do not need Node
            node=shutil.which('node')
            expo_ready=bool(node and (PROJECT/'node_modules/expo/bin/cli').is_file())
            add('Node.js / Expo',expo_ready,'Ready' if expo_ready else 'Install Node.js and the app dependencies.')
        add('Chatbot Python environment',(BACKEND/'.venv/Scripts/python.exe').is_file(),'Ready' if (BACKEND/'.venv/Scripts/python.exe').is_file() else 'Create the rag-bot virtual environment and install requirements.txt.')
        try:directory,python=voice_settings(env);voice_ready=(directory/'app.py').is_file() and python.is_file()
        except Exception:voice_ready=False
        add('Whisper files and Python',voice_ready,'Ready' if voice_ready else 'Check BB_WHISPER_SERVICE_DIR and the Whisper virtual environment.')
        ollama=shutil.which('ollama') or str(Path(os.environ.get('LOCALAPPDATA',''))/'Programs/Ollama/ollama.exe')
        ollama_exists=Path(ollama).is_file()
        add('Ollama',ollama_exists,'Ready' if ollama_exists else 'Install Ollama to use local AI services.')
        host=(env.get('OLLAMA_HOST') or 'http://127.0.0.1:11434').rstrip('/')
        tags=read_url(host+'/api/tags');models=[]
        if tags:
            try:models=[item.get('name','') for item in json.loads(tags).get('models',[])]
            except (ValueError,AttributeError):models=[]
        required=[env.get('CHAT_MODEL') or 'qwen3:4b',env.get('CHAT_EMBED_MODEL') or 'nomic-embed-text']
        missing=[name for name in required if not any(model==name or model==name+':latest' for model in models)]
        add('Ollama models',bool(tags) and not missing,'Installed' if tags and not missing else ('Missing: '+', '.join(missing) if tags else 'Start Ollama to check the configured chat and embedding models.'))
        # A host set up by the installer is 'stateless': it needs no server key, and enrollment
        # supplies the public address and the Ngrok token when the tunnel starts.
        host=(env.get('GATEWAY_MODE') or '').strip().lower()=='stateless'
        key_name='SUPABASE_ANON_KEY' if host else 'SUPABASE_SERVICE_ROLE_KEY'
        db_ready=bool(env.get('SUPABASE_URL') and env.get(key_name))
        add('Supabase backend',db_ready,'Configured' if db_ready else 'Set the Supabase URL and %s key in the shared .env.'%('public' if host else 'server'))
        key_ready=len(env.get('RAG_API_KEY',''))>=24
        add('Mobile gateway key',key_ready,'Configured' if key_ready else 'Set BB_MOBILE_API_KEY in the shared .env.')
        mobile_endpoint=env.get('EXPO_PUBLIC_RAG_API_URL','').rstrip('/')
        voice_endpoint=env.get('EXPO_PUBLIC_WHISPER_API_URL','').rstrip('/')
        endpoint_ready=(mobile_endpoint.startswith('https://') and mobile_endpoint==voice_endpoint)
        enrolled=False
        if host:
            try:enrolled=node_agent.NodeAgent(env.get('SUPABASE_URL'),env.get('SUPABASE_ANON_KEY')).enrolled
            except Exception:enrolled=False
        enroll_first='Enroll this computer under Setup > This computer.'
        add('Public HTTPS endpoint',endpoint_ready or enrolled,'Configured: '+mobile_endpoint if endpoint_ready else 'Provided when the tunnel starts.' if enrolled else enroll_first if host else 'Start the internet tunnel to configure the account endpoint for mobile and voice.')
        binary=self.ngrok_binary();authenticated=self.ngrok_authenticated()
        add('Ngrok app',bool(binary),'Installed' if binary else 'Not installed. Use the official download link below.')
        add('Ngrok account token',authenticated or enrolled,'Configured' if authenticated else 'Provided by enrollment.' if enrolled else enroll_first if host else 'Not configured. Add your token locally with ngrok config add-authtoken.')
        return checks
    def powershell(self, script, env=None):
        executable = Path(os.environ.get('SystemRoot','C:/Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        result = subprocess.run([str(executable),'-NoProfile','-NonInteractive','-Command',script],
            capture_output=True,text=True,encoding='utf-8-sig',timeout=25,env=env,
            creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise RuntimeError('Windows could not inspect or control the selected service. Run this panel using the same Windows account that started it.')
        return json.loads(result.stdout or '[]')

    def snapshot(self):
        return self.powershell(SNAPSHOT_SCRIPT)

    def matches(self, service, process):
        command = normalized(process.get('command'))
        name = (process.get('name') or '').casefold()
        if not process.get('started') or not command or process['pid'] == os.getpid():
            return False
        if service.id == 'expo':
            return name == 'node.exe' and (
                normalized(PROJECT/'node_modules/expo/bin/cli') in command or
                (normalized(PROJECT/'node_modules/@expo/cli') in command)
            ) and bool(re.search(r'\bstart\b', command))
        if service.id == 'ngrok':
            executable=self.ngrok_binary()
            return bool(executable and name=='ngrok.exe' and normalized(executable) in command and re.search(r'\bhttp\b',command) and re.search(r'\b8503\b',command) and normalized(self.private/'ngrok-agent.log') in command)
        if service.id == 'api':
            return name in {'python.exe','pythonw.exe'} and normalized(BACKEND) in command and bool(re.search(r'\bmobile_api\.py\b',command))
        if service.id == 'launcher':
            return name in {'python.exe','pythonw.exe'} and normalized(BACKEND) in command and bool(re.search(r'\bstart_all\.py\b',command))
        if service.id == 'whisper':
            env = self.settings()
            directory = Path(env.get('WHISPER_SERVICE_DIR') or PROJECT.parent/'whisper-server')
            python_paths = [env.get('WHISPER_PYTHON'),directory/'venv/Scripts/python.exe',directory/'.venv/Scripts/python.exe']
            return name in {'python.exe','pythonw.exe'} and any(normalized(p) in command for p in python_paths if p) and bool(re.search(r'\buvicorn\s+app:app\b',command)) and bool(re.search(r'--port\s+'+str(service.port)+r'\b',command))
        if service.id == 'ollama':
            host = urlparse(self.settings().get('OLLAMA_HOST') or 'http://localhost:11434').hostname
            if host not in {'localhost','127.0.0.1'}: return False
            candidates = [Path(os.environ.get('LOCALAPPDATA',''))/'Programs/Ollama']
            found = shutil.which('ollama')
            if found: candidates.append(Path(found).parent)
            server = name=='ollama app.exe' or (name=='ollama.exe' and bool(re.search(r'\b(?:serve|runner)\b',command)))
            return server and any(normalized(p)+'/' in command for p in candidates)
        return False

    def isolated_ollama(self):
        """True when this install runs its own Ollama (own port and own models folder)."""
        return bool(self.settings().get('OLLAMA_MODELS'))

    def targets(self, service, snapshot):
        processes = snapshot.get('processes') or []
        selected = {p['pid']:p for p in processes if self.matches(service,p)}
        if service.id == 'ollama' and self.isolated_ollama():
            # A system-wide Ollama (tray app on port 11434) must neither block this
            # install's own Ollama from starting nor be stopped by it.
            owners = {p['pid'] for p in snapshot.get('ports',[]) if p['port'] == service.port}
            selected = {pid:p for pid,p in selected.items() if pid in owners}
        # Only descendants of a verified service process are included, never
        # arbitrary node/python processes or the control panel's parent.
        changed = True
        while changed:
            changed = False
            for p in processes:
                if p.get('parent') in selected and p['pid'] not in selected and p['pid'] != os.getpid() and p.get('started') and p.get('command'):
                    if p['started'] >= selected[p['parent']]['started']:
                        selected[p['pid']] = p; changed = True
        return list(selected.values())

    def status(self, service, snapshot):
        targets = self.targets(service,snapshot)
        owners = {p['pid'] for p in snapshot.get('ports',[]) if p['port'] == service.port}
        if targets:
            allowed_ports={service.port,8082} if service.id=='expo' else {service.port}
            listening = any(p['pid'] in {t['pid'] for t in targets} and p['port'] in allowed_ports for p in snapshot.get('ports',[]))
            return {'label':'Running' if listening else 'Starting / not listening','running':True,'targets':targets}
        if owners: return {'label':'Port in use by another process','running':False,'targets':[]}
        return {'label':'Stopped','running':False,'targets':[]}

    def start(self, service_id, expo_mode='lan', by_supervisor=False):
        with self.lock:
            service = next(s for s in self.services() if s.id == service_id)
            state = self.status(service,self.snapshot())
            if state['running']: return service.title+' is already running.'
            if state['label'] != 'Stopped': raise RuntimeError(f'Port {service.port} belongs to another process; it was left alone.')
            env = os.environ.copy(); settings = self.settings(); cwd = PROJECT
            env['PYTHONUNBUFFERED']='1'
            key = settings.get('RAG_API_KEY') or ''
            pooled=None
            if service_id == 'ngrok':
                executable=self.ngrok_binary()
                if not executable: raise RuntimeError('Ngrok is not installed. Download the Windows agent from https://ngrok.com/downloads/windows, then reopen this dashboard.')
                if not by_supervisor: self.pool.resume()
                pooled=self.pooled_ngrok(executable)
                if pooled:
                    # Enrolled computer: join the barangay's shared address with the
                    # token from Supabase Vault (this process's environment only).
                    arguments,extra_env,shared_url=pooled
                    env.update(extra_env)
                    if not pool_tunnel.gateway_healthy():
                        return 'This computer will join the shared address automatically once the Chatbot API is ready.'
                else:
                    if not self.ngrok_authenticated(): raise RuntimeError('Ngrok is installed but not linked to your account. Run ngrok config add-authtoken locally in Command Prompt; do not paste the token into this chat.')
                    arguments=[str(executable),'http','8503','--log',str(self.private/'ngrok-agent.log'),'--log-format','json']
                cwd=BACKEND
            elif service_id == 'api':
                if len(key)<24: raise RuntimeError('Configure RAG_API_KEY in the private backend .env first.')
                for k,v in settings.items():
                    if v is not None: env[k] = v
                arguments = [str(BACKEND/'.venv/Scripts/python.exe'),str(BACKEND/'mobile_api.py'),'--host','0.0.0.0','--port',str(service.port)]
                cwd = BACKEND
            elif service_id == 'whisper':
                if len(key)<24: raise RuntimeError('Configure the chatbot key before starting Whisper.')
                cwd, python = voice_settings(settings)
                arguments = [str(python),'-m','uvicorn','app:app','--host','127.0.0.1','--port',str(service.port)]
                env['WHISPER_API_KEY'] = settings.get('VOICE_UPSTREAM_API_KEY') or key
                env['OLLAMA_MODEL'] = settings.get('VOICE_LLM_MODEL') or 'qwen3:8b'
                env['HF_HUB_OFFLINE'] = '1'
                if settings.get('HF_HOME'): env['HF_HOME'] = settings['HF_HOME']
                if settings.get('OLLAMA_HOST'): env['OLLAMA_URL'] = settings['OLLAMA_HOST']
                for k in ['WHISPER_MODEL','WHISPER_DEVICE','WHISPER_COMPUTE_TYPE','WHISPER_LANGUAGE']:
                    if settings.get(k): env[k] = settings[k]
            elif service_id == 'ollama':
                target = urlparse(settings.get('OLLAMA_HOST') or 'http://localhost:11434')
                if target.hostname not in {'localhost','127.0.0.1'}: raise RuntimeError('This panel cannot start a remote Ollama server.')
                executable = shutil.which('ollama') or str(Path(os.environ.get('LOCALAPPDATA',''))/'Programs/Ollama/ollama.exe')
                arguments = [executable,'serve']; env['OLLAMA_HOST'] = settings.get('OLLAMA_HOST') or 'http://localhost:11434'
                if settings.get('OLLAMA_MODELS'): env['OLLAMA_MODELS'] = settings['OLLAMA_MODELS']
            else:
                node = shutil.which('node')
                if not node: raise RuntimeError('Node.js is not installed or is missing from PATH.')
                mode=(expo_mode or 'lan').strip().lower()
                if mode not in {'lan','tunnel'}: raise ValueError('Expo mode must be lan or tunnel.')
                arguments = [node,str(PROJECT/'node_modules/expo/bin/cli'),'start',f'--{mode}','--port',str(service.port),'--max-workers','2']
                for k in ['EXPO_PUBLIC_RAG_API_URL','EXPO_PUBLIC_RAG_API_KEY','REACT_NATIVE_PACKAGER_HOSTNAME','EXPO_PACKAGER_PROXY_URL']:
                    env.pop(k,None)
            with (self.private/f'control-{service_id}.log').open('ab') as log:
                process=subprocess.Popen(arguments,cwd=cwd,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
            self.record_event(service_id,f'Start requested; PID {process.pid}.')
            if service_id=='ngrok':
                for _ in range(48):
                    public_url=self.ngrok_public_url()
                    if public_url:
                        self.save_ngrok_endpoint(public_url)
                        self.record_event(service_id,'Tunnel ready; local mobile endpoint values updated.')
                        if pooled: return f'This computer joined the shared address {public_url}. Residents are served by whichever approved computers are online.'
                        return f'Public tunnel connected at {public_url}. Mobile, voice and the website status check now use this account endpoint. Restart Expo if it was already running so it reloads the updated URL.'
                    time.sleep(0.25)
                return 'Ngrok did not publish an HTTPS URL for port 8503. Check the Ngrok logs and account connection.'
            return service.title+' is starting. Its status will update shortly.'

    def stop(self, service_id, by_user=True):
        with self.lock:
            # An operator stopping the tunnel keeps this computer out of the
            # shared address until they start it again.
            if service_id=='ngrok' and by_user: self.pool.pause()
            service = next(s for s in self.services() if s.id == service_id)
            targets = self.targets(service,self.snapshot())
            if not targets: return service.title+' is already stopped (or not managed by this project).'
            result=self.stop_targets(targets,service.title)
            self.record_event(service_id,'Stopped verified service processes.')
            return result

    def stop_targets(self, targets, title):
        # Stop the Ollama tray supervisor first to prevent auto-restart;
        # then stop children before other parent processes.
        targets.sort(key=lambda p: (0 if p.get('name','').casefold()=='ollama app.exe' else 1, -p['pid']))
        env = os.environ.copy(); env['BB_CONTROL_TARGETS'] = json.dumps(targets)
        results = self.powershell(STOP_SCRIPT,env=env)
        if isinstance(results,dict): results=[results]
        if any(not item.get('stopped') for item in results):
            raise RuntimeError('A process changed before shutdown and was left alone. Refresh the panel and try again.')
        return title+' stopped.'

    def start_all(self, expo_mode='lan', include_expo=True):
        with self.lock:
            messages=[]
            for key in ['ollama','whisper','api','ngrok']+(['expo'] if include_expo else []):
                try: messages.append(self.start(key,expo_mode=expo_mode) if key=='expo' else self.start(key))
                except Exception as error: messages.append(next(s.title for s in self.services() if s.id==key)+': '+str(error))
            return messages

    def stop_all(self):
        with self.lock:
            messages=[]
            # A running one-click starter must not relaunch a service while
            # Stop all is shutting it down. The dashboard itself is excluded.
            launcher=Service('launcher','Startup launcher','',0,'')
            targets=self.targets(launcher,self.snapshot())
            if targets: messages.append(self.stop_targets(targets,launcher.title))
            for key in ['expo','ngrok','api','whisper','ollama']:
                try: messages.append(self.stop(key))
                except Exception as error: messages.append(str(error))
            return messages

    def expo_info(self,snapshot):
        service=next(s for s in self.services() if s.id=='expo')
        targets=self.targets(service,snapshot);ids={p['pid'] for p in targets}
        allowed={8081,8082}
        for target in targets:
            match=re.search(r'--port\s+(\d+)',target.get('command') or '')
            if match:allowed.add(int(match[1]))
        ports={item['port'] for item in snapshot.get('ports',[]) if item['pid'] in ids and item['port'] in allowed}
        return expo_connection(ports,PROJECT)

    def expo_qr(self,url):
        return qr_png(url,PROJECT)

    def logs(self,service_id,**filters):
        return DashboardLogs(self.private,PROJECT,self.settings()).collect(service_id,**filters)

    def log_tail(self,service_id):
        return self.logs(service_id,lines=24)['text']

    def record_event(self,service_id,message):
        line=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='seconds')+f' [{service_id}] '+message+'\n'
        with (self.private/'service-control.log').open('a',encoding='utf-8') as output:output.write(line)
