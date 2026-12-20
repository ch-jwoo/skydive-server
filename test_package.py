"""Refresh the APM distribution with python test_package.py --refresh."""
from pathlib import Path
import sys
import unittest

from skydive_server import INPUTS

ROOT = Path(__file__).resolve().parent
SKILL = ROOT/'.apm/skills/skydive-server'
FILES = ['LICENSE', 'skydive_server.py', 'wsl-client.sh', 'windows/LICENSE.Wangnov',
         *('windows/'+name for name in INPUTS)]


class PackageTests(unittest.TestCase):
    def test_distribution(self):
        self.assertEqual({p.relative_to(SKILL).as_posix() for p in SKILL.rglob('*') if p.is_file()
                          and '__pycache__' not in p.parts}, {'SKILL.md', *FILES})
        for name in FILES:
            self.assertEqual((ROOT/name).read_bytes(), (SKILL/name).read_bytes(), name)
        text = (SKILL/'SKILL.md').read_text(encoding='utf8')
        for rule in ('before computer use', 'run `start` once', 'submit "TASK"', 'result ID', 'uncertain', 'Windows UAC'):
            self.assertIn(rule, text)


if __name__ == '__main__':
    if sys.argv[1:] == ['--refresh']:
        for name in FILES:
            out = SKILL/name
            out.parent.mkdir(exist_ok=True)
            out.write_bytes((ROOT/name).read_bytes())
    else:
        unittest.main()
