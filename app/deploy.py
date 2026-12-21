"""Prepare a reviewed, dependency-free Python release in a fresh directory.
No application code is executed during preparation.
"""
import argparse
import json
import re
from pathlib import Path
from .release import read_package


def prepare(package, destination, entry, approved_sha256):
    package, destination = Path(package), Path(destination)
    record, payload, digest = read_package(package, approved_sha256)
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_-]*\.py', entry) or entry not in record['files']:
        raise ValueError('Entry must be a packaged root Python script')
    for p in (destination, *destination.parents):
        if p.is_symlink() or getattr(p,'is_junction',lambda:False)():
            raise ValueError('Linked destination')
    destination.mkdir(exist_ok=False)
    for n,data in payload.items():
        p=destination/n
        p.parent.mkdir(parents=True,exist_ok=True)
        with p.open('xb') as f: f.write(data)
    (destination/'install.bat').write_text('@echo off\ncd /d "%~dp0"\nif exist .venv exit /b 1\npy -3.12 -I -m venv --without-pip .venv\nexit /b %errorlevel%\n',encoding='ascii')
    (destination/'start.bat').write_text(f'@echo off\ncd /d "%~dp0"\nif not exist .venv\\Scripts\\python.exe exit /b 1\n.venv\\Scripts\\python.exe -E -s "{entry}"\nexit /b %errorlevel%\n',encoding='ascii')
    result={'package_sha256':digest,'commit':record.get('commit'),'entry':entry,'python':'3.12','dependencies':'stdlib-only','status':'prepared'}
    (destination/'deployment.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('package'); p.add_argument('destination'); p.add_argument('entry'); p.add_argument('--approve-sha256',required=True)
    a=p.parse_args(); print(prepare(a.package,a.destination,a.entry,a.approve_sha256))

if __name__=='__main__': main()
