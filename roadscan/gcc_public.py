"""Bounded parallel collection of official GCC public project and contractor evidence."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import re

from .ingest import import_gcc_project_detail, import_gcc_contractor_history

DETAIL_URL = 'https://portal.chennaicorporation.gov.in/gcc/citizen-details/location-service/ser_completed_projects.jsp'
HISTORY_URL = 'https://erp.chennaicorporation.gov.in/pgr/citizen/ContractorListDet.jsp'


def _download(url, path, payload=None):
    if not path.exists():
        request = Request(url, data=urlencode(payload).encode() if payload else None,
                          headers={'User-Agent': 'ROADSCAN public records research'})
        with urlopen(request, timeout=25) as response:
            path.write_bytes(response.read())
    return path


def collect_project_details(db, directory, workers=4, limit=None):
    """Fetch in parallel; validate and write to the registry in the calling process."""
    from bs4 import BeautifulSoup
    if not 1 <= workers <= 8:
        raise ValueError('Use between 1 and 8 workers for public endpoints')
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    projects = [r for r in db.search('project') if r['payload'].get('financial_year') and r['payload'].get('estimate_number')]
    projects.sort(key=lambda r: (r['payload'].get('detail_source_id') is not None, r['id']))
    if limit is not None:
        projects = projects[:limit]
    def fetch(row):
        estimate = row['payload']['estimate_number']
        if not re.fullmatch(r'[A-Z0-9/-]+', str(estimate)):
            return estimate, None, 'Invalid estimate identifier'
        path = directory / (estimate.replace('/', '-') + '.html')
        try:
            _download(DETAIL_URL, path, {'proId': estimate})
            soup = BeautifulSoup(path.read_bytes(), 'html.parser')
            fields = {cells[0].get_text(' ', strip=True): cells[1].get_text(' ', strip=True)
                      for tr in soup.find_all('tr') if len(cells := tr.find_all(['th','td'], recursive=False)) == 2}
            if fields.get('Estimate Number') != estimate or not fields.get('Project Name'):
                path.unlink(missing_ok=True)
                return estimate, None, 'Unexpected project response'
            return estimate, path, None
        except (OSError, ValueError) as error:
            return estimate, None, str(error)
    imported, failures = 0, []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for estimate, path, error in pool.map(fetch, projects):
            if error:
                failures.append({'estimate_number': estimate, 'error': error})
                continue
            try:
                import_gcc_project_detail(db, path, DETAIL_URL + '?' + urlencode({'proId': estimate}))
                imported += 1
            except (ValueError, OSError) as error:
                failures.append({'estimate_number': estimate, 'error': str(error)})
            if imported and imported % 50 == 0:
                print(f'GCC project detail records preserved: {imported}', flush=True)
    return {'requested': len(projects), 'imported': imported, 'failures': failures}


def collect_contractor_histories(db, directory, contractors, workers=4):
    """Retrieve known code/name pairs; do not generate guesses for contractor IDs."""
    if not 1 <= workers <= 8:
        raise ValueError('Use between 1 and 8 workers for public endpoints')
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    def fetch(entry):
        code, name = entry['code'], entry['name']
        if not re.fullmatch(r'[A-Z][0-9]+', str(code)) or not name:
            return code, None, None, 'Invalid published contractor identifier'
        url = HISTORY_URL + '?' + urlencode({'ContCode': code, 'ContName': name,
                      'fromDate': '01/01/2010', 'toDate': '18/12/2026'})
        path = directory / (code + '.html')
        try:
            _download(url, path)
            return code, path, url, None
        except (OSError, ValueError) as error:
            return code, None, url, str(error)
    result = {'histories': [], 'failures': []}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for code, path, url, error in pool.map(fetch, contractors):
            if not error:
                try:
                    count = import_gcc_contractor_history(db, path, url, verify_publication=True)
                    result['histories'].append({'code': code, 'work_order_lines': count})
                    continue
                except (ValueError, OSError) as failure:
                    error = str(failure)
            result['failures'].append({'code': code, 'error': error})
    return result
