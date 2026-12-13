"""Turns dist\\BosesBantay-Host-Setup.zip into ONE double-clickable program: dist\\BosesBantay-Setup.exe

Uses IExpress, the self-extracting-installer maker that is built into every Windows
computer (nothing to install). Run it on Windows:

    python installer\\build_exe.py            # builds the zip first if it is missing, then the .exe
    python installer\\build_exe.py --sed-only # only write the IExpress recipe (for checking)

What the finished .exe does when someone double-clicks it: unpacks the setup into
%LOCALAPPDATA%\\BosesBantay\\setup-files and opens the setup window. It holds the same
files as the zip, so it contains no private keys either.
The .exe is not code-signed, so Windows SmartScreen may say "Windows protected your PC":
choose More info > Run anyway.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MOBILE = HERE.parent
ZIP_NAME = 'BosesBantay-Host-Setup.zip'
EXE_NAME = 'BosesBantay-Setup.exe'

INSTALL_CMD = r'''@echo off
title Boses Bantay setup
echo Preparing Boses Bantay setup... the setup window opens in a moment.
set "DEST=%LOCALAPPDATA%\BosesBantay\setup-files"
if exist "%DEST%" rmdir /s /q "%DEST%" >nul 2>nul
mkdir "%DEST%" >nul 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath '%~dp0BosesBantay-Host-Setup.zip' -DestinationPath '%DEST%' -Force"
if errorlevel 1 (
  echo.
  echo Could not unpack the setup files. Please try again.
  pause
  exit /b 1
)
call "%DEST%\Setup-BosesBantay.cmd"
exit /b 0
'''

SED = r'''[Version]
Class=IEXPRESS
SEDVersion=3
[Options]
PackagePurpose=InstallApp
ShowInstallProgramWindow=0
HideExtractAnimation=1
UseLongFileName=1
InsideCompressed=0
CAB_FixedSize=0
CAB_ResvCodeSigning=0
RebootMode=N
InstallPrompt=%InstallPrompt%
DisplayLicense=%DisplayLicense%
FinishMessage=%FinishMessage%
TargetName=%TargetName%
FriendlyName=%FriendlyName%
AppLaunched=%AppLaunched%
PostInstallCmd=%PostInstallCmd%
AdminQuietInstCmd=%AdminQuietInstCmd%
UserQuietInstCmd=%UserQuietInstCmd%
SourceFiles=SourceFiles
[Strings]
InstallPrompt=
DisplayLicense=
FinishMessage=
TargetName={target}
FriendlyName=Boses Bantay Setup
AppLaunched=cmd /c Install.cmd
PostInstallCmd=<None>
AdminQuietInstCmd=
UserQuietInstCmd=
FILE0="Install.cmd"
FILE1="{zip}"
[SourceFiles]
SourceFiles0={folder}\
[SourceFiles0]
%FILE0%=
%FILE1%=
'''


def crlf(text):
    return text.replace('\r\n', '\n').replace('\n', '\r\n')


def write_recipe(folder, target):
    """Writes Install.cmd and the IExpress recipe into folder; returns the recipe path."""
    folder = Path(folder)
    (folder / 'Install.cmd').write_bytes(crlf(INSTALL_CMD).encode('ascii'))
    recipe = folder / 'setup.sed'
    recipe.write_bytes(crlf(SED.format(target=target, zip=ZIP_NAME, folder=str(folder).rstrip('\\'))).encode('ascii', 'replace'))
    return recipe


def build_exe(zip_path, out=None, sed_only=False):
    zip_path = Path(zip_path)
    if not zip_path.is_file():
        raise SystemExit(f'The setup zip was not found: {zip_path}')
    out = Path(out or zip_path.with_name(EXE_NAME))
    work = Path(tempfile.mkdtemp(prefix='bb-exe-'))
    try:
        shutil.copy2(zip_path, work / ZIP_NAME)
        recipe = write_recipe(work, out)
        if sed_only:
            return recipe
        iexpress = shutil.which('iexpress') or str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'iexpress.exe')
        if os.name != 'nt' or not Path(iexpress).is_file():
            raise SystemExit('IExpress is only on Windows. Run this on a Windows computer.')
        out.unlink(missing_ok=True)
        subprocess.run([iexpress, '/N', '/Q', str(recipe)], check=False)
        previous = -1
        for _ in range(240):  # IExpress can return before it has finished writing
            time.sleep(0.5)
            size = out.stat().st_size if out.exists() else -1
            if size > 0 and size == previous:
                return out
            previous = size
        raise SystemExit('IExpress did not produce the .exe. Run this again, or send me the message above.')
    finally:
        if not sed_only:
            shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Build the one-file Boses Bantay setup program (.exe).')
    parser.add_argument('--zip', type=Path, default=MOBILE / 'dist' / ZIP_NAME)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--sed-only', action='store_true')
    args = parser.parse_args(argv)
    if not args.zip.is_file():
        sys.path.insert(0, str(HERE))
        import build_package
        print('Building the setup zip first...')
        build_package.build(MOBILE, None, None, args.zip)
    result = build_exe(args.zip, args.out, args.sed_only)
    print(f'Recipe written: {result}' if args.sed_only else f'Built {result}\nDouble-click it to install.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
