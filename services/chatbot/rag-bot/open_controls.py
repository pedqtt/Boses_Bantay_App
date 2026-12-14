"""Launch the native BosesBantay Services desktop app (or optional web UI)."""
import argparse
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen
import webbrowser

ROOT=Path(__file__).resolve().parent
URL='http://127.0.0.1:8504'

def healthy():
    try:
        with urlopen(URL+'/_stcore/health',timeout=1) as response:
            return response.read().decode().strip()=='ok'
    except Exception:
        return False

def open_web():
    import streamlit
    if not (ROOT/'control_dashboard.py').is_file():raise RuntimeError('The optional web dashboard file is missing.')
    if not healthy():
        private=ROOT/'.private';private.mkdir(exist_ok=True)
        with (private/'control-dashboard.log').open('ab') as output:
            process=subprocess.Popen([sys.executable,'-m','streamlit','run',str(ROOT/'control_dashboard.py'),
                '--server.address','127.0.0.1','--server.port','8504','--server.headless','true',
                '--browser.gatherUsageStats','false'],cwd=ROOT,stdout=output,stderr=output,
                creationflags=subprocess.CREATE_NO_WINDOW)
        deadline=time.monotonic()+25
        while not healthy():
            if process.poll() is not None or time.monotonic()>deadline:
                raise RuntimeError('The optional web UI could not start. Check .private/control-dashboard.log; port 8504 may be in use.')
            time.sleep(.5)
    webbrowser.open(URL)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true',help='Check desktop UI setup without starting services.')
    parser.add_argument('--web',action='store_true',help='Open the optional Streamlit dashboard in a browser.')
    args=parser.parse_args()
    if not (ROOT/'desktop_controls.py').is_file():raise RuntimeError('The desktop controls UI file is missing.')
    if args.check:
        import tkinter
        from service_controller import ServiceController
        ServiceController()
        print('Desktop controls setup OK. No services started or stopped.')
        return 0
    if args.web:
        open_web();return 0
    import single_instance
    if single_instance.send('show'):return 0  # already running, perhaps with its window closed
    from desktop_controls import run
    run()
    return 0

if __name__=='__main__':
    try:sys.exit(main())
    except Exception as error:
        try:
            from tkinter import messagebox
            messagebox.showerror('BosesBantay Services App','Could not open the local services app.\n\n'+str(error))
        except Exception:
            print('Could not open server controls: '+str(error),file=sys.stderr)
        sys.exit(1)
