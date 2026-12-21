"""Build the local UI Automation adapter with Windows .NET Framework 4.8 SDK."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile


def build():
    src = Path(__file__).resolve().parent
    win = Path(os.environ['WINDIR'])
    sdk = Path(os.environ['ProgramFiles(x86)'])/'Microsoft SDKs/Windows/v10.0A/bin/NETFX 4.8 Tools/x64'
    csc = win/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    cache = Path(os.environ['LOCALAPPDATA'])/'skydive-server'
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        folder = Path(tmp)
        def run(*args):
            subprocess.run(args, cwd=folder, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        run(sdk/'TlbImp.exe', win/'System32/UIAutomationCore.dll', '/out:UIANative.dll',
            '/namespace:UIA', '/silent', '/machine:X64')
        run(csc, '/nologo', '/optimize+', '/platform:x64', '/codepage:65001', '/target:exe',
            '/out:dispatch.exe', '/link:UIANative.dll', '/r:System.Security.dll',
            '/r:System.Web.Extensions.dll', *(src/(n+'.cs') for n in
               ('Activity','Client','Dispatch','Draft','Focus','Native','Ticket','TaskStore')))
        exe = folder/'dispatch.exe'
        digest = hashlib.sha256(exe.read_bytes()).hexdigest()
        target = cache/(digest+'.exe')
        if not target.exists():
            exe.rename(target)
        print(digest)


if __name__ == '__main__':
    build()
