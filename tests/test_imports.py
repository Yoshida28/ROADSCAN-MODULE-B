import json
import tempfile
import unittest
from pathlib import Path
from roadscan.core import Registry
from roadscan.ingest import import_geojson, match_osm, quality_issues, evaluate, import_osm_xml, import_gcc_projects, import_gcc_contractor_history, match_road_names
from roadscan.output import complaint_pdf


class ImportsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = Registry(self.root / 'registry.sqlite')
        self.addCleanup(self.db.close)

    def test_osm_import_preserves_way_and_requires_review(self):
        source = self.root / 'osm.json'
        source.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
            {'id': 'way/123', 'type': 'Feature', 'geometry': {'type': 'LineString',
              'coordinates': [[80.2, 13.05], [80.21, 13.05]]},
             'properties': {'name': 'Example Road', 'highway': 'residential', 'surface': 'asphalt'}}]}))
        import_geojson(self.db, source, 'OpenStreetMap', 'https://www.openstreetmap.org', 'osm')
        osm = self.db.get('osm', 'way/123')
        self.assertEqual(osm['payload']['surface'], 'asphalt')
        self.assertEqual(osm['status'], 'EXTRACTED')
        self.db.put('segment', 's', {'road_id': 'r', 'name': 'Example Road', 'geometry':
                    [[80.2, 13.05], [80.21, 13.05]]})
        matches = match_osm(self.db, 's')
        self.assertEqual(matches[0]['payload']['osm_id'], 'way/123')
        self.assertEqual(matches[0]['status'], 'PENDING_REVIEW')
        self.assertEqual(len(self.db.search('match')), 1)

    def test_osm_xml_way_geometry_and_tags(self):
        path = self.root / 'map.osm'
        path.write_text("""<osm version="0.6">
            <node id="1" lat="13.05" lon="80.2"/>
            <node id="2" lat="13.05" lon="80.21"/>
            <way id="12"><nd ref="1"/><nd ref="2"/>
              <tag k="highway" v="residential"/><tag k="name" v="Example"/></way>
            <way id="13"><nd ref="1"/><nd ref="2"/><tag k="building" v="yes"/></way>
            </osm>""")
        self.assertEqual(import_osm_xml(self.db, path, 'https://www.openstreetmap.org')['imported'], 1)
        record = self.db.get('osm', 'way/12')
        self.assertEqual(record['payload']['geometry'], [[80.2, 13.05], [80.21, 13.05]])
        self.assertEqual(record['payload']['highway'], 'residential')

    def test_gcc_projects_preserves_id_and_does_not_infer_contractor(self):
        path = self.root / 'projects.html'
        path.write_text("""<table><tr><th>Zone</th><th>Div</th><th>Project Name</th><th>Details</th></tr>
            <tr><td>09</td><td>111</td><td>Improve example road</td>
            <td><button class="btn-popup" data-id="NJ/2025-26/1">Details</button></td></tr></table>""")
        self.assertEqual(import_gcc_projects(self.db, path, 'https://example.invalid', '2025-26'), 1)
        record = self.db.get('project', 'gcc:NJ/2025-26/1')
        self.assertEqual(record['payload']['division'], '111')
        self.assertEqual(record['status'], 'EXTRACTED')
        self.assertEqual(self.db.search('contractor'), [])

    def test_osm_only_location_requires_review(self):
        self.db.put('osm', 'way/1', {'name': 'Example', 'geometry':
                    [[80.2, 13.05], [80.21, 13.05]]})
        result = self.db.assess({'issue_id': 'i', 'video_id': 'v', 'defect_category': 'pothole',
                   'detection_timestamp': '2026-01-02T00:00:00Z', 'detection_confidence': .9,
                   'latitude': 13.05, 'longitude': 80.205})
        self.assertEqual(result['outcome'], 'REQUIRES_MANUAL_REVIEW')
        self.assertEqual(result['osm_candidates'][0]['id'], 'way/1')
        self.assertIsNone(result['authority_id'])

    def test_work_order_history_records_execution_without_liability(self):
        path = self.root / 'history.html'
        path.write_text("""<table><tr><th>Executing Department</th><th>Jurisdiction</th>
             <th>Estimate Number</th><th>Name of the Work</th><th>Work Order Number</th>
             <th>Tender Finalized Value For WO</th><th>Work Commencement date</th>
             <th>Contractor Period</th><th>Expected Completion date</th><th>Sum of Mile stone percentage</th>
             <th>Work Completion date</th><th>Total Payment Released</th></tr>
             <tr><td>BR</td><td>N171</td><td>estimate</td><td>Repair</td><td>order</td>
             <td>500</td><td>01/01/2017</td><td>90</td><td>01/04/2017</td><td>100</td>
             <td>01/04/2017</td><td>490</td></tr></table>""")
        url = 'https://example.invalid/?ContCode=AB1&ContName=Example'
        self.assertEqual(import_gcc_contractor_history(self.db, path, url), 1)
        self.assertEqual(self.db.get('contractor', 'gcc:AB1')['payload']['name'], 'Example')
        self.assertEqual(self.db.get('contract', 'gcc:order')['payload']['work_order_number'], 'order')
        self.assertEqual(self.db.search('assignment'), [])
        self.assertEqual(self.db.get('award', 'gcc:order')['payload']['role'], 'EXECUTING')
        contract=self.db.get('contract','gcc:order')['payload']
        self.assertEqual(contract['actual_start_date'],'2017-01-01')
        self.assertEqual(contract['actual_completion_date'],'2017-04-01')
        self.assertEqual(contract['work_period_days_as_published'],90)
        self.assertEqual(contract['maintenance_status'],'UNKNOWN')
        self.assertNotIn('dlp_expiry_date',contract)

    def test_name_only_match_never_verifies_geometry(self):
        self.db.put('road', 'r', {'name': 'Example Road'})
        self.db.put('osm', 'way/1', {'name': 'Example Road', 'geometry':
                    [[80.2, 13.05], [80.21, 13.05]]})
        self.assertEqual(match_road_names(self.db), 1)
        record = self.db.get('match', 'road:r:way/1')
        self.assertEqual(record['status'], 'PENDING_REVIEW')
        self.assertIsNone(record['payload']['criteria']['geometry_fraction'])
        self.assertEqual(self.db.search('segment'), [])

    def test_quality_flags_unsourced_road_and_missing_award(self):
        self.db.put('road', 'r', {'name': 'Example'})
        self.db.put('assignment', 'a', {'role': 'AWARDED'})
        issues = quality_issues(self.db)
        self.assertIn('UNVERIFIED_ROAD_GEOMETRY', {x['code'] for x in issues})
        self.assertIn('MISSING_AWARD_EVIDENCE', {x['code'] for x in issues})

    def test_ground_truth_metrics_do_not_count_unknown_as_positive(self):
        result = evaluate([{'expected': 'a', 'predicted': 'a'}, {'expected': 'b', 'predicted': None},
                           {'expected': None, 'predicted': 'x'}])
        self.assertEqual(result['precision'], .5)
        self.assertEqual(result['recall'], .5)

    def test_pdf_generation(self):
        output = self.root / 'complaint.pdf'
        complaint_pdf({'id': 'example', 'text': 'Test draft', 'defect': {}}, output)
        self.assertTrue(output.read_bytes().startswith(b'%PDF-'))
