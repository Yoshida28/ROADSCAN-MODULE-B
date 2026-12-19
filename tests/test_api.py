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

    def test_map_shows_all_geometry_and_preserves_source(self):
        from gzip import decompress
        import json
        from roadscan.core import Registry
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'registry.sqlite'
            db = Registry(path)
            source_path = Path(directory) / 'official.txt'
            source_path.write_text('source document')
            source = db.add_document(source_path, 'Fixture', 'https://example.invalid')
            db.put('road', 'road', {'name': 'Sample Road'}, source, 'VERIFIED')
            db.put('segment', 'segment', {'road_id': 'road', 'name': 'Sample Road',
                   'geometry': [[80.2, 13.05], [80.21, 13.06]]}, source, 'VERIFIED')
            db.put('project', 'project', {'name': 'Sample work', 'segment_ids': ['segment']}, source, 'VERIFIED')
            db.put('award', 'award', {'project_id': 'project', 'role': 'SELECTED'}, source, 'VERIFIED')
            db.put('contract', 'contract', {'project_id': 'project'}, source, 'VERIFIED')
            db.put('obligation', 'obligation', {'contract_id': 'contract'}, source, 'VERIFIED')
            db.put('osm', 'way/1', {'name':'Sample OSM', 'geometry': [[80.2, 13.05], [80.21, 13.06]]}, source, 'EXTRACTED')
            db.put('match', 'segment:way/1', {'segment_id':'segment', 'osm_id':'way/1'}, source, 'PENDING_REVIEW')
            db.close()
            client = create_app(path).test_client()
            with client.get('/') as page:
                self.assertEqual(page.status_code, 200)
            overview = client.get('/api/map/segments', headers={'Accept-Encoding': 'gzip'})
            self.assertEqual(json.loads(decompress(overview.data))[0][0], 'segment')
            detail = client.get('/api/map/segments/segment').json
            self.assertEqual(detail['awards'][0]['payload']['role'], 'SELECTED')
            self.assertEqual(detail['obligations'][0]['id'], 'obligation')
            self.assertEqual(detail['osm_ways'][0]['id'], 'way/1')
            self.assertEqual(client.get('/api/map/osm/way/1').json['matches'][0]['status'], 'PENDING_REVIEW')
            self.assertEqual(detail['sources'][0]['id'], source)
            self.assertEqual(client.get('/api/map/segments/unknown').status_code, 404)
            self.assertEqual(client.get(f'/api/documents/{source}/download').data, b'source document')

    def test_lightweight_geometry_preserves_endpoints_and_original(self):
        from roadscan.map_api import simplify_line
        line = [[80.20, 13.05], [80.201, 13.050001], [80.202, 13.05]]
        self.assertEqual(simplify_line(line), [line[0], line[-1]])
        self.assertEqual(len(line), 3)
        bent = [[80.20, 13.05], [80.201, 13.051], [80.202, 13.05]]
        self.assertEqual(simplify_line(bent), bent)
