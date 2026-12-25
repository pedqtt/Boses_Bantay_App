"""Launch the native BosesBantay Services desktop app."""
import argparse
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parent

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true',help='Check desktop UI setup without starting services.')
    args=parser.parse_args()
    if not (ROOT/'desktop_controls.py').is_file():raise RuntimeError('The desktop controls UI file is missing.')
    if args.check:
        import tkinter
        from service_controller import ServiceController
        ServiceController()
        print('Desktop controls setup OK. No services started or stopped.')
        return 0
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
