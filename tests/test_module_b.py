import tempfile
import unittest
from pathlib import Path

from roadscan.core import Registry


class ModuleBTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = Registry(self.root / 'registry.sqlite3')
        self.addCleanup(self.db.close)
        document = self.root / 'evidence.txt'
        document.write_text('Synthetic test evidence only')
        self.source = self.db.add_document(document, 'Test authority', 'https://example.invalid/doc')
        self.db.put('authority', 'a', {'name': 'Test authority'}, self.source, 'VERIFIED')
        self.db.put('road', 'r', {'name': 'Test Road'}, self.source, 'VERIFIED')
        self.segment = {'road_id': 'r', 'maintenance_authority_id': 'a',
                        'geometry': [[80.20, 13.05], [80.21, 13.05]]}
        self.db.put('segment', 's', self.segment, self.source, 'VERIFIED')
        self.defect = {'issue_id': 'i', 'video_id': 'v', 'defect_category': 'pothole',
                       'detection_confidence': .9, 'detection_timestamp': '2026-01-02T10:00:00Z',
                       'latitude': 13.05, 'longitude': 80.205, 'gps_accuracy': 5}

    def add_assignment(self, role='AWARDED', obligation='MAINTENANCE', expiry='2027-01-01'):
        self.db.put('contractor', 'c', {'name': 'Test Company'}, self.source, 'VERIFIED')
        self.db.put('project', 'p', {'name': 'Test work', 'segment_ids': ['s'],
            'category': 'MAINTENANCE', 'geometry': [[80.20, 13.05], [80.21, 13.05]]}, self.source, 'VERIFIED')
        self.db.put('contract', 'k', {'project_id': 'p', 'agreement_number': 'test'}, self.source, 'VERIFIED')
        self.db.put('award', 'aw', {'project_id':'p','contract_id':'k','contractor_id':'c','role':role}, self.source, 'VERIFIED')
        self.db.put('assignment', 'x', {'award_id':'aw','project_id': 'p', 'contract_id': 'k', 'segment_id': 's',
            'contractor_id': 'c', 'authority_id': 'a', 'role': role,
            'award_source_id': self.source, 'obligations': [{'type': obligation, 'start': '2025-01-01',
            'end': expiry, 'defect_categories': ['pothole'], 'source_id': self.source}]}, self.source, 'VERIFIED')

    def test_indexed_matching_and_authority_only(self):
        assessment = self.db.assess(self.defect)
        self.assertEqual(assessment['outcome'], 'AUTHORITY_ONLY')
        self.assertEqual(assessment['authority_id'], 'a')

    def test_unmatched_gps_is_unknown(self):
        self.assertEqual(self.db.assess(dict(self.defect, longitude=81))['outcome'], 'UNKNOWN')

    def test_close_road_is_ambiguous(self):
        self.db.put('segment', 't', dict(self.segment, geometry=[[80.2, 13.05001], [80.21, 13.05001]]), self.source, 'VERIFIED')
        self.assertEqual(self.db.assess(self.defect)['outcome'], 'MULTIPLE_CANDIDATES')

    def test_ambiguous_carriageways_preserve_common_verified_road_and_recipient(self):
        self.db.put('segment','parallel',dict(self.segment,geometry=[[80.2,13.05001],[80.21,13.05001]]),
                    self.source,'VERIFIED')
        result=self.db.assess(self.defect)
        self.assertEqual(result['outcome'],'MULTIPLE_CANDIDATES')
        self.assertEqual(result['road_id'],'r')
        self.assertEqual(result['authority_id'],'a')
        self.assertIsNone(result['segment_id'])
        self.assertIsNone(result['contractor_id'])

    def test_accurate_fix_can_distinguish_parallel_segment(self):
        self.db.put('segment','parallel',dict(self.segment,geometry=[[80.2,13.05013],[80.21,13.05013]]),
                    self.source,'VERIFIED')
        result=self.db.assess(self.defect)
        self.assertEqual(result['outcome'],'AUTHORITY_ONLY')
        self.assertEqual(result['segment_id'],'s')
        self.assertEqual(len(result['candidates']),2)

    def test_name_and_direction_can_suggest_road_in_ambiguous_location(self):
        self.db.put('road','other',{'name':'Cross Street'},self.source,'VERIFIED')
        self.db.put('segment','other-s',{'road_id':'other','maintenance_authority_id':'a',
            'geometry':[[80.205,13.049],[80.205,13.051]]},self.source,'VERIFIED')
        self.db.put('osm','way/1',{'name':'Test Road','geometry':self.segment['geometry']},self.source,'EXTRACTED')
        result=self.db.assess(self.defect)
        self.assertEqual(result['outcome'],'MULTIPLE_CANDIDATES')
        self.assertEqual(result['probable_road_id'],'r')
        self.assertIsNone(result['contractor_id'])

    def test_manual_assessment_review_is_evidence_backed_and_reused(self):
        self.db.put('segment','parallel',dict(self.segment,geometry=[[80.2,13.05001],[80.21,13.05001]]),
                    self.source,'VERIFIED')
        self.assertEqual(self.db.assess(self.defect)['outcome'],'MULTIPLE_CANDIDATES')
        with self.assertRaises(ValueError):
            self.db.review_assessment('i','s',None,'Reviewed')
        result=self.db.review_assessment('i','s',self.source,'Inspected annotated GPS evidence')
        self.assertEqual(result['segment_id'],'s')
        self.assertEqual(result['outcome'],'AUTHORITY_ONLY')
        self.assertEqual(self.db.assess(self.defect)['segment_id'],'s')
        self.assertEqual(self.db.generate_complaint(self.defect)['assessment']['segment_id'],'s')
        with self.assertRaises(ValueError):
            self.db.review_assessment('i','missing',self.source,'Reviewed')

    def test_named_osm_geometry_disagreement_requires_review(self):
        self.db.put('road','r',{'name':'7th Cross Road'},self.source,'VERIFIED')
        self.db.put('osm','way/1',{'name':'8th Cross Road','highway':'residential',
                    'geometry':self.segment['geometry']},self.source,'EXTRACTED')
        result=self.db.assess(self.defect)
        self.assertEqual(result['outcome'],'REQUIRES_MANUAL_REVIEW')
        self.assertIsNone(result['authority_id'])

    def test_verified_attribution_requires_award_and_active_scope(self):
        self.add_assignment()
        result = self.db.assess(self.defect)
        self.assertEqual(result['outcome'], 'VERIFIED_CONTRACTOR')
        self.assertEqual(result['contractor_id'], 'c')

    def test_lowest_bidder_is_not_attributed(self):
        self.add_assignment(role='LOWEST_BIDDER')
        result = self.db.assess(self.defect)
        self.assertEqual(result['outcome'], 'AUTHORITY_ONLY')
        self.assertIsNone(result.get('contractor_id'))

    def test_conflicting_award_cannot_verify_contractor(self):
        self.add_assignment()
        award=self.db.get('award','aw')
        self.db.put('award','aw',award['payload'],self.source,'CONFLICTED')
        self.assertNotEqual(self.db.assess(self.defect)['outcome'],'VERIFIED_CONTRACTOR')

    def test_draft_clause_cannot_establish_actual_maintenance(self):
        self.add_assignment()
        row=self.db.get('assignment','x')
        row['payload']['obligations'][0]['document_type']='DRAFT'
        self.db.put('assignment','x',row['payload'],self.source,'VERIFIED')
        self.assertNotEqual(self.db.assess(self.defect)['outcome'],'VERIFIED_CONTRACTOR')

    def test_later_separate_maintenance_survives_dlp_expiry(self):
        self.add_assignment(obligation='DLP',expiry='2025-12-31')
        row=self.db.get('assignment','x')
        row['payload']['obligations'].append({'type':'MAINTENANCE','start':'2026-01-01','end':'2026-06-30',
            'defect_categories':['pothole'],'source_id':self.source})
        self.db.put('assignment','x',row['payload'],self.source,'VERIFIED')
        result=self.db.assess(self.defect)
        self.assertEqual(result['outcome'],'VERIFIED_CONTRACTOR')
        self.assertEqual(result['obligation']['type'],'MAINTENANCE')

    def test_expired_obligation_does_not_establish_current_responsibility(self):
        self.add_assignment(expiry='2025-12-31')
        self.assertNotEqual(self.db.assess(self.defect)['outcome'], 'VERIFIED_CONTRACTOR')

    def test_project_partial_geometry_is_respected(self):
        self.add_assignment()
        self.db.put('project', 'p', {'name': 'Test work', 'segment_ids': ['s'],
            'category': 'MAINTENANCE', 'geometry': [[80.20, 13.05], [80.201, 13.05]]}, self.source, 'VERIFIED')
        self.assertEqual(self.db.assess(self.defect)['outcome'], 'AUTHORITY_ONLY')

    def test_import_replay_keeps_history_and_counts(self):
        self.db.put('segment', 's', self.segment, self.source, 'VERIFIED')
        self.assertEqual(len(self.db.history('segment', 's')), 1)
        self.db.put('segment', 's', dict(self.segment, name='Changed'), self.source, 'PENDING_REVIEW')
        self.assertEqual(len(self.db.history('segment', 's')), 2)

    def test_complaint_omits_unverified_contractor_and_tracks_approval(self):
        self.add_assignment(role='LOWEST_BIDDER')
        complaint = self.db.generate_complaint(self.defect)
        self.assertNotIn('Test Company', complaint['text'])
        self.assertEqual(complaint['status'], 'PENDING_APPROVAL')
        with self.assertRaises(ValueError):
            self.db.transition(complaint['id'], 'SUBMITTED')
        self.db.transition(complaint['id'], 'SUBMITTED', 'External receipt', authorized=True)
        self.assertEqual(self.db.complaint(complaint['id'])['status'], 'SUBMITTED')

    def test_repeat_inspection_preserves_evidence_and_reopens(self):
        import json
        complaint = self.db.generate_complaint(self.defect)
        identity = complaint['id']
        self.db.transition(identity, 'SUBMITTED', 'Synthetic receipt', authorized=True)
        for status in ('ACKNOWLEDGED', 'UNDER_REVIEW', 'ACTION_TAKEN'):
            self.db.transition(identity, status, 'Synthetic workflow event')
        report, photo = self.root / 'inspection.json', self.root / 'inspection.txt'
        inspection = {'inspector': 'Fixture operator', 'observed_at': '2026-01-03T10:00:00Z',
                      'longitude': self.defect['longitude'], 'latitude': self.defect['latitude'], 'result': 'REPAIRED'}
        report.write_text(json.dumps(inspection | {'longitude': 81}))
        photo.write_text('Synthetic inspection evidence')
        with self.assertRaises(ValueError):
            self.db.inspect_complaint(identity, report, photo)
        report.write_text(json.dumps(inspection))
        result = self.db.inspect_complaint(identity, report, photo)
        self.assertEqual(result['status'], 'RESOLVED')
        event = json.loads(result['events'][-1]['note'])
        self.assertTrue(self.db.has_document(event['evidence_source_id']))
        report.write_text(json.dumps(inspection | {'result': 'NOT_REPAIRED', 'observed_at': '2026-01-04T10:00:00Z'}))
        self.assertEqual(self.db.inspect_complaint(identity, report, photo)['status'], 'REOPENED')

    def test_conflicting_source_requires_review(self):
        other = self.root / 'other.txt'
        other.write_text('Contradictory synthetic evidence')
        source = self.db.add_document(other, 'Test authority', 'https://example.invalid/other')
        self.db.put('segment', 's', dict(self.segment, maintenance_authority_id='another'), source, 'EXTRACTED')
        self.assertEqual(self.db.get('segment', 's')['status'], 'CONFLICTED')
        self.assertEqual(self.db.assess(self.defect)['outcome'], 'REQUIRES_MANUAL_REVIEW')

    def test_rejected_assignment_is_excluded(self):
        self.add_assignment()
        row = self.db.get('assignment', 'x')
        self.db.put('assignment', 'x', row['payload'], self.source, 'REJECTED')
        self.assertEqual(self.db.assess(self.defect)['outcome'], 'AUTHORITY_ONLY')

    def test_reimport_does_not_erase_manual_verification(self):
        self.db.put('road', 'r', {'name': 'Test Road'}, self.source, 'EXTRACTED')
        self.assertEqual(self.db.get('road', 'r')['status'], 'VERIFIED')

    def test_no_verification_without_document(self):
        with self.assertRaises(ValueError):
            self.db.put('road', 'unsourced', {'name': 'Unknown'}, None, 'VERIFIED')


if __name__ == '__main__':
    unittest.main()
