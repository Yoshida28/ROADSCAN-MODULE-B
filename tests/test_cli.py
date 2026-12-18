import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CliTest(unittest.TestCase):
    def test_local_cli_import_search_and_verify(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'records.json'
            path.write_text(json.dumps([{'kind': 'road', 'id': 'r', 'payload': {'name': 'Road 1'}}]))
            base = [sys.executable, '-m', 'roadscan', '--db', str(root / 'registry.sqlite')]
            subprocess.run(base + ['import-records', str(path), '--organization', 'Test', '--url', 'https://example.invalid'],
                           check=True, capture_output=True)
            rows = json.loads(subprocess.check_output(base + ['search', '--kind', 'road']))
            self.assertEqual(rows[0]['status'], 'EXTRACTED')
            subprocess.run(base + ['review', 'road', 'r', 'VERIFIED', '--note', 'Reviewed test source'],
                           check=True, capture_output=True)
            rows = json.loads(subprocess.check_output(base + ['search', '--kind', 'road']))
            self.assertEqual(rows[0]['status'], 'VERIFIED')
