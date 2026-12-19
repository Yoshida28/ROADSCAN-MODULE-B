import tempfile
import unittest
from pathlib import Path
from roadscan.core import Registry
from roadscan.osm import match_citywide


class CitywideMatchingTest(unittest.TestCase):
    def test_match_supports_partial_parallel_and_unmatched(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Registry(Path(directory) / 'registry.sqlite3')
            self.addCleanup(db.close)
            source_path = Path(directory) / 'official.txt'
            source_path.write_text('Test road inventory')
            source = db.add_document(source_path, 'Fixture authority', 'https://example.invalid')
            db.put('road', 'r', {'name': 'Example Road'}, source, 'VERIFIED')
            db.put('segment', 's', {'road_id': 'r', 'name': 'Example Road',
                'geometry': [[80.2,13.05],[80.202,13.05]], 'classification': 'INTERIOR_ROAD'}, source, 'VERIFIED')
            db.put('segment', 'unmatched', {'road_id': 'r',
                'geometry': [[80.25,13.06],[80.252,13.06]]}, source, 'VERIFIED')
            db.put('osm', 'way/1', {'name':'Example Road','highway':'residential',
                'geometry': [[80.2,13.05],[80.201,13.05]]}, source, 'EXTRACTED')
            db.put('osm', 'way/2', {'name':'Example Road','highway':'residential',
                'geometry': [[80.201,13.05],[80.202,13.05]]}, source, 'EXTRACTED')
            db.put('osm', 'way/3', {'name':'Other Street','highway':'residential',
                'geometry': [[80.201,13.049],[80.201,13.051]]}, source, 'EXTRACTED')
            result=match_citywide(db)
            self.assertEqual(result['segments_processed'],2)
            matches=[row for row in db.search('match') if row['payload'].get('segment_id')=='s' and row['payload'].get('osm_id')]
            scores={row['payload']['osm_id']:row['payload']['score'] for row in matches}
            self.assertGreater(scores['way/1'],scores.get('way/3',0))
            self.assertGreater(scores['way/2'],scores.get('way/3',0))
            self.assertEqual(db.get('match','osm-search:unmatched')['payload']['outcome'],'UNMATCHED')

            parallel = match_citywide(db, workers=2)
            self.assertEqual(parallel, result)
            self.assertEqual(db.get('match','osm-search:unmatched')['payload']['outcome'],'UNMATCHED')

            reviewed = db.get('match', 's:way/1')
            db.put('match', reviewed['id'], reviewed['payload'], source, 'VERIFIED')
            db.put_many([('match', reviewed['id'], reviewed['payload'], source, 'PENDING_REVIEW')],
                        preserve_reviewed_matches=True)
            self.assertEqual(db.get('match', reviewed['id'])['status'], 'VERIFIED')
