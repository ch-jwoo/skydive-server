"""Build a review candidate. Never update launcher pins or publish from this script."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

import skydive_server as server

ROOT = Path(__file__).resolve().parent


def package_adapter(folder, binary, digest):
    if hashlib.sha256(binary).hexdigest() != digest:
        raise ValueError('Unexpected build output')
    pe = int.from_bytes(binary[60:64], 'little')
    if binary[:2] != b'MZ' or binary[pe:pe+6] != b'PE\0\0\x64\x86':
        raise ValueError('Expected AMD64 PE')
    folder.mkdir(exist_ok=True)
    package = folder/f'skydive-adapter-{server.ADAPTER_VERSION}-win-x64-net48.zip'
    with zipfile.ZipFile(package, 'x') as archive:
        for name, data in (
            ('manifest.json', json.dumps(server.adapter_manifest(digest), sort_keys=True).encode()),
            ('adapter.exe', binary),
            ('LICENSE', (ROOT/'LICENSE').read_bytes()),
            ('LICENSE.Wangnov', (ROOT/'windows/LICENSE.Wangnov').read_bytes()),
        ):
            archive.writestr(zipfile.ZipInfo(name), data)
    checksum = hashlib.sha256(package.read_bytes()).hexdigest()
    server.read_package(package, checksum, digest)
    return package, checksum


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--sdk-dir', type=Path, help='Absolute folder containing Microsoft x64 TlbImp 4.8.3928.0')
    args = parser.parse_args()
    server.check_adapter_host()
    digest = server.build_digest(args.sdk_dir)
    exe = server.adapter_path(digest)
    with server.verified(exe, digest):
        package, checksum = package_adapter(ROOT/'dist', exe.read_bytes(), digest)
    print(package.name)
    print(f'PACKAGE_SHA256 = {checksum!r}')
    print(f'ADAPTER_SHA256 = {digest!r}')


if __name__ == '__main__':
    main()
