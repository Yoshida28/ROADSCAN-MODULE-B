import importlib.util
import tempfile
import unittest
from pathlib import Path
from roadscan.core import Registry
from roadscan.osm import import_osm_extract


@unittest.skipUnless(importlib.util.find_spec('osmium'), 'Install osmium to exercise OSM extract ingestion')
class OSMExtractTest(unittest.TestCase):
    def test_extract_includes_crossing_road_and_excludes_remote_way(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db = Registry(root / 'registry.sqlite3')
            self.addCleanup(db.close)
            path = root / 'fixture.osm'
            path.write_text("""<osm version="0.6" generator="test">
              <node id="1" version="1" lat="13" lon="80.1"/>
              <node id="2" version="1" lat="13" lon="80.3"/>
              <node id="3" version="1" lat="14" lon="80.1"/>
              <node id="4" version="1" lat="14" lon="80.3"/>
              <way id="10" version="2"><nd ref="1"/><nd ref="2"/><tag k="highway" v="primary"/><tag k="name" v="Crossing"/></way>
              <way id="11" version="1"><nd ref="3"/><nd ref="4"/><tag k="highway" v="residential"/></way>
              </osm>""")
            result = import_osm_extract(db, path, 'https://example.invalid/osm', (80.15,12.9,80.25,13.1))
            self.assertEqual(result['imported'], 1)
            row = db.get('osm', 'way/10')
            self.assertEqual(row['payload']['osm_version'], '2')
            self.assertEqual(row['payload']['geometry'], [[80.1,13.0],[80.3,13.0]])
            self.assertIsNone(db.get('osm', 'way/11'))
            self.assertTrue(db.has_document(row['source_id']))
