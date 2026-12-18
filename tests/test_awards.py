import tempfile
import unittest
from pathlib import Path
from roadscan.core import Registry
from roadscan.awards import parse_resolution_rows, import_resolution_awards


class AwardsTest(unittest.TestCase):
    def test_multiline_and_repeated_file_packages_remain_distinct(self):
        pages = {77: '''1 B3/4635/2020 -1 I,II,IV & V SPL Infrastructure Pvt Ltd 48748244.65
            11 B3/4635/2020 -11 XI & XIII Thomas Iyyadurai Infrastructure
            Pvt Ltd 44739523.59''',
            78: '''3 B3/3145/2020 6 Example Contractor 25017076.05
            4 B3/3145/2020 6 Other Contractor 25167205.27'''}
        rows = parse_resolution_rows(pages)
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[1]['contractor_name'],'Thomas Iyyadurai Infrastructure Pvt Ltd')
        self.assertEqual(rows[2]['file_reference'], rows[3]['file_reference'])
        self.assertNotEqual(rows[2]['package_number'],rows[3]['package_number'])

    def test_award_records_do_not_infer_dlp_or_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db=Registry(root/'test.sqlite3')
            self.addCleanup(db.close)
            path=root/'source.txt';path.write_text('Synthetic resolution fixture')
            source=db.add_document(path,'GCC','https://example.invalid')
            rows=parse_resolution_rows({77:'1 B3/4635/2020 -1 I Example Contractor 48748244.65'})
            stats=import_resolution_awards(db, rows, source)
            self.assertEqual(stats['awards'],1)
            award=db.search('award')[0]
            self.assertEqual(award['status'],'VERIFIED')
            self.assertEqual(award['payload']['role'],'AWARDED')
            contract=db.search('contract')[0]
            self.assertEqual(contract['payload']['maintenance_status'],'UNKNOWN')
            self.assertIsNone(contract['payload'].get('actual_completion_date'))
            self.assertEqual(db.search('assignment'),[])
