import tempfile
import unittest
from pathlib import Path
from roadscan.core import Registry
from roadscan.gcc import match_project_roads


class ProjectScopeTest(unittest.TestCase):
    def test_spelling_variant_uses_ward_and_ordinal_without_verifying_extent(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory);db=Registry(p/'registry.sqlite3');self.addCleanup(db.close)
            f=p/'source';f.write_text('Synthetic fixture');source=db.add_document(f,'Agency','https://example.invalid')
            for rid,name,ward in [('correct','Test Nagar 6nd Cross Street','023'),('wrong','Test Nagar 4th Cross Street','023'),('outside','Test Nagar 6th Cross Street','024')]:
                db.put('road',rid,{'name':name,'ward':ward},source,'VERIFIED')
            db.put('project','project',{'name':'Relaying at Test Nagar 6th Cross Street (Part) in Division-23','division':'23'},source,'EXTRACTED')
            match_project_roads(db)
            rows=[r for r in db.search('match') if r['payload'].get('project_id')=='project']
            self.assertEqual([r['payload']['road_id'] for r in rows],['correct'])
            self.assertEqual(rows[0]['status'],'PENDING_REVIEW')
            self.assertNotIn('segment_ids',db.get('project','project')['payload'])
