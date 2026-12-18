import json
import tempfile
import unittest
from pathlib import Path

from roadscan.core import Registry
from roadscan.gcc import import_road_page, import_boundaries, verify_bus_route_authority, verify_municipal_jurisdiction


class GCCGISTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.db = Registry(self.path / 'registry.sqlite3')
        self.addCleanup(self.db.close)

    def test_official_ids_preserved_and_department_not_guessed(self):
        source = self.path / 'roads.geojson'
        source.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
            {'geometry': {'type': 'MultiLineString', 'coordinates': [
                [[80.2, 13.05], [80.21, 13.05]], [[80.22, 13.05], [80.23, 13.05]]]},
             'properties': {'objectid': 1, 'road_id': '92452', 'road_name': 'Example Street',
                            'type': 'Interior', 'new_ward': '001', 'new_zone': '01',
                            'department': 'E/R', 'first_length_of_the_road_in_met': '200'}}
        ]}))
        self.assertEqual(import_road_page(self.db, source, 'https://example.invalid'), 1)
        road = self.db.get('road', 'gcc-road:92452')
        self.assertEqual(road['payload']['name'], 'Example Street')
        self.assertEqual(road['payload']['ward'], '001')
        self.assertEqual(road['status'], 'VERIFIED')
        self.assertEqual(len(self.db.search('segment')), 2)
        candidates = self.db.candidates((80.205, 13.05))
        self.assertEqual(len(candidates), 1)
        self.assertNotIn('maintenance_authority_id', candidates[0]['payload'])
        self.assertEqual(candidates[0]['payload']['source_department'], 'E/R')

    def test_bus_route_authority_requires_name_zone_ward_and_type(self):
        path = self.path / 'original.html'
        path.write_text('<table><tr><td>1</td><td>I</td><td>6</td><td>Example Road</td><td>200</td></tr></table>')
        official = self.db.add_document(path, 'GCC', 'https://example.invalid')
        self.db.put('authority', 'gcc', {'name':'Greater Chennai Corporation'}, official, 'VERIFIED')
        for identity, ward in [('match','006'), ('different-ward','007')]:
            self.db.put('segment', identity, {'name':'Example Road','zone':'01','ward':ward,
                'type_as_published':'BRR','geometry':[[80.2,13.05],[80.21,13.05]]}, official, 'VERIFIED')
        result = verify_bus_route_authority(self.db, path, 'https://example.invalid/brr', official)
        self.assertEqual(result['verified_segments'], 1)
        self.assertEqual(self.db.get('segment','match')['payload']['maintenance_authority_id'], 'gcc')
        self.assertNotIn('maintenance_authority_id', self.db.get('segment','different-ward')['payload'])

    def test_official_municipal_category_supports_routing_excluding_other_agencies(self):
        path=self.path/'department.html'
        path.write_text('The Greater Chennai Corporation maintains 471 Bus Route Roads and 34640 interior roads.')
        source=self.db.add_document(path,'GCC','https://example.invalid/dept')
        self.db.put('authority','gcc',{'name':'GCC'},source,'VERIFIED')
        for identity,kind,department in [('interior','Interior','E/R'),('highway','Highways','R'),('private','Private','Private'),
                                          ('retired','Interior','Demolished'),('missing','BRR',None)]:
            self.db.put('segment',identity,{'road_id':identity,'type_as_published':kind,'source_department':department,
                'geometry':[[80.2,13.05],[80.21,13.05]]},source,'VERIFIED')
        result=verify_municipal_jurisdiction(self.db,path,'https://example.invalid/dept')
        self.assertEqual(result['new_verified_segments'],1)
        self.assertEqual(self.db.get('segment','interior')['payload']['maintenance_authority_id'],'gcc')
        for identity in ('highway','private','retired','missing'):
            self.assertNotIn('maintenance_authority_id',self.db.get('segment',identity)['payload'])

    def test_boundary_extraction(self):
        path = self.path / 'ward.geojson'
        path.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
            {'geometry': {'type': 'Polygon', 'coordinates': [[[80,13],[81,13],[81,14],[80,13]]]},
             'properties': {'objectid': 1, 'pro_ward_n': 5, 'pro_z_no': 1}}]}))
        self.assertEqual(import_boundaries(self.db, path, 'https://example.invalid', 'ward'), 1)
        self.assertEqual(self.db.get('boundary','gcc-ward:5')['payload']['zone'], '1')

    def test_batch_rolls_back_if_record_invalid(self):
        with self.assertRaises(ValueError):
            self.db.put_many([('road','r',{'name':'Road'},None,'EXTRACTED'),
                              ('segment','s',{'geometry':[[80,13]]},None,'EXTRACTED')])
        self.assertIsNone(self.db.get('road','r'))
