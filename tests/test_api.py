import tempfile
import unittest
from pathlib import Path
from roadscan.api import create_app


class ApiTests(unittest.TestCase):
    def test_module_a_unknown_and_bad_input(self):
        with tempfile.TemporaryDirectory() as directory:
            client = create_app(Path(directory) / 'registry.sqlite').test_client()
            response = client.post('/api/assessments', json={
                'issue_id': 'x', 'video_id': 'vid', 'defect_category': 'pothole',
                'detection_timestamp': '2026-12-18T12:00:00+05:30',
                'detection_confidence': .83, 'latitude': 13.05, 'longitude': 80.2})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json['outcome'], 'UNKNOWN')
            self.assertEqual(client.post('/api/assessments', json={}).status_code, 400)
            self.assertEqual(client.get('/api/coverage').json, [])
