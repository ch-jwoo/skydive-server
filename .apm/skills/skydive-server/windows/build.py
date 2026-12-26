"""Build the local UI Automation adapter with Windows .NET Framework 4.8 SDK."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile


# Microsoft.Net.4.8.SDK 4.8.3928.2, sdk_tools48.cab, FL_TlbImp_exe_amd64_ln.
TLBIMP_48_X64 = '66eb7ae95e623aa3925f680c8f4f8da6aa27bf8c9115c873da609cca2429fcb4'


def importer(sdk_dir, folder):
    if sdk_dir is None:
        return Path(os.environ['ProgramFiles(x86)'])/'Microsoft SDKs/Windows/v10.0A/bin/NETFX 4.8 Tools/x64/TlbImp.exe'
    if not sdk_dir.is_absolute():
        raise ValueError('Expected absolute SDK directory')
    # Only stage the verified executable. Do not load DLLs or config from the supplied path.
    data = (sdk_dir/'TlbImp.exe').read_bytes()
    if hashlib.sha256(data).hexdigest() != TLBIMP_48_X64:
        raise ValueError('Expected Microsoft x64 TlbImp 4.8.3928.0')
    target = folder/'TlbImp.exe'
    with target.open('xb') as output:
        output.write(data)
    return target


def build(sdk_dir=None):
    src = Path(__file__).resolve().parent
    win = Path(os.environ['WINDIR'])
    csc = win/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    cache = Path(os.environ['LOCALAPPDATA'])/'skydive-server'
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        folder = Path(tmp)
        def run(*args):
            subprocess.run(args, cwd=folder, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        run(importer(sdk_dir, folder), win/'System32/UIAutomationCore.dll', '/out:UIANative.dll',
            '/namespace:UIA', '/silent', '/machine:X64')
        run(csc, '/nologo', '/optimize+', '/platform:x64', '/codepage:65001', '/target:exe',
            '/out:dispatch.exe', '/link:UIANative.dll', '/r:System.Security.dll',
            '/r:System.Web.Extensions.dll', *(src/(n+'.cs') for n in
               ('Activity','Client','Diagnostics','Dispatch','Draft','Focus','Native','Ticket','TaskStore')))
        exe = folder/'dispatch.exe'
        digest = hashlib.sha256(exe.read_bytes()).hexdigest()
        target = cache/(digest+'.exe')
        if not target.exists():
            exe.rename(target)
        print(digest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--sdk-dir', type=Path)
    build(parser.parse_args().sdk_dir)
