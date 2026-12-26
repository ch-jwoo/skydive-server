import os
from pathlib import Path
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.name == 'posix', 'WSL wrapper')
class WrapperTests(unittest.TestCase):
    def test_tool_lookup_cannot_consume_task(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, script in {
                'uv.exe': 'cat >/dev/null; pwd',
                'wslpath': 'echo "$2"',
                'apm-cli/Scripts/python.exe': 'if [ "$3" = submit ]; then cat; else echo "$3"; fi',
            }.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('#!/bin/sh\n' + script + '\n')
                path.chmod(0o755)
            wrapper = Path(__file__).resolve().with_name('wsl-client.sh')
            task = '제목 한 번 확인\n'.encode()
            output = subprocess.check_output(
                ['sh', wrapper, 'submit', '--stdin'], cwd=root, input=task,
                env=dict(os.environ, PATH=folder + ':' + os.environ['PATH']))
            self.assertEqual(output, task)
            for action in ('prepare', 'wait', 'diagnose', 'diagnose-write'):
                output = subprocess.check_output(
                    ['sh', wrapper, action], cwd=root,
                    env=dict(os.environ, PATH=folder + ':' + os.environ['PATH']))
                self.assertEqual(output.strip().decode(), action)
