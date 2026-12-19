"""Open-format data ingestion and reviewable cross-reference suggestions."""
import hashlib
import json
from difflib import SequenceMatcher
from pathlib import Path

from .core import canonical, distance, lines


def import_geojson(db, path, organization, url, kind):
    if kind not in {'segment', 'osm', 'boundary'}:
        raise ValueError('GeoJSON import supports segment, osm, or boundary')
    path = Path(path)
    collection = json.loads(path.read_text())
    if collection.get('type') != 'FeatureCollection':
        raise ValueError('Expected GeoJSON FeatureCollection')
    source = db.add_document(path, organization, url)
    count = 0
    for feature in collection['features']:
        data = feature.get('properties') or {}
        identity = str(feature.get('id') or data.get('id') or
                       hashlib.sha256(canonical(feature).encode()).hexdigest()[:24])
        data = {**data, 'geometry': feature['geometry']}
        if kind == 'segment':
            road_id = str(data.get('road_id') or identity)
            if not db.get('road', road_id):
                db.put('road', road_id, {k: v for k, v in data.items() if k != 'geometry'}, source, 'EXTRACTED')
            data['road_id'] = road_id
        db.put(kind, identity, data, source, 'EXTRACTED')
        count += 1
    return count


def import_records(db, path, organization, url):
    path = Path(path)
    records = json.loads(path.read_text())
    if not isinstance(records, list):
        raise ValueError('Expected a JSON array of record objects')
    source = db.add_document(path, organization, url)
    for record in records:
        # Imported assertions enter the review queue; verification is a separate action.
        db.put(record['kind'], record['id'], record['payload'], source, 'EXTRACTED')
    return len(records)


def match_osm(db, segment_id, radius=35):
    segment = db.get('segment', segment_id)
    if not segment:
        raise ValueError('Unknown official segment')
    payload = segment['payload']
    geometry = lines(payload.get('geometry'))
    road = db.get('road', payload.get('road_id'))
    road_data = road['payload'] if road else {}
    official_names = [payload.get('name'), road_data.get('name'), *road_data.get('alternative_names', [])]
    candidates = {}
    points = [point for line in geometry for point in line]
    # Sample along every edge, including long edges crossing short OSM ways.
    for line in geometry:
        for a, b in zip(line, line[1:]):
            steps = max(1, int(max(abs(a[0]-b[0]), abs(a[1]-b[1])) * 111320 / radius))
            for i in range(steps):
                ratio = i / steps
                points.append([a[0]+ratio*(b[0]-a[0]), a[1]+ratio*(b[1]-a[1])])
    for point in points:
        for row in db.candidates(point, radius, 'osm'):
            candidates[row['id']] = row
    result = []
    for identity, row in candidates.items():
        data = row['payload']
        nearby = sum(distance(point, data['geometry']) <= radius for point in points) / len(points)
        osm_name = str(data.get('name') or '').casefold()
        name = max((SequenceMatcher(None, str(n).casefold(), osm_name).ratio()
                    for n in official_names if n and osm_name), default=0)
        ward = int(bool(payload.get('ward') and payload.get('ward') == data.get('ward')))
        zone = int(bool(payload.get('zone') and payload.get('zone') == data.get('zone')))
        score = round(.55 * nearby + .35 * name + .05 * ward + .05 * zone, 3)
        match_id = f'{segment_id}:{identity}'
        existing = db.get('match', match_id)
        if not existing or existing['status'] in {'PENDING_REVIEW', 'UNVERIFIED', 'EXTRACTED'}:
            db.put('match', match_id, {'segment_id': segment_id, 'road_id': payload.get('road_id'),
                   'osm_id': identity, 'score': score, 'criteria': {'geometry_fraction': nearby,
                   'name_similarity': name, 'ward_match': ward, 'zone_match': zone}},
                   row['source_id'], 'PENDING_REVIEW')
        result.append(db.get('match', match_id))
    return sorted(result, key=lambda row: -row['payload']['score'])


def quality_issues(db):
    import re
    from collections import defaultdict

    issues = []
    contractors = defaultdict(list)
    for row in db.search():
        p, kind = row['payload'], row['kind']
        codes = []
        if kind in {'road', 'segment'} and (not p.get('geometry') or row['status'] != 'VERIFIED'):
            codes.append('UNVERIFIED_ROAD_GEOMETRY')
        if kind == 'segment' and not db.verified('authority', p.get('maintenance_authority_id')):
            codes.append('MISSING_VERIFIED_AUTHORITY')
        if kind == 'assignment' and not db.has_document(p.get('award_source_id')):
            codes.append('MISSING_AWARD_EVIDENCE')
        if kind == 'project' and not p.get('segment_ids'):
            codes.append('MISSING_ROAD_ASSOCIATION')
        if kind == 'contract':
            for key, code in [('agreement_number', 'MISSING_AGREEMENT'), ('actual_completion_date', 'MISSING_COMPLETION_DATE'),
                              ('dlp_expiry_date', 'MISSING_DLP')]:
                if not p.get(key):
                    codes.append(code)
        if kind == 'contractor' and p.get('name'):
            name = re.sub(r'[^\w]', '', p['name'].casefold())
            contractors[name].append(row['id'])
        if row['status'] in {'CONFLICTED','EXPIRED'}:
            codes.append(row['status'])
        for code in codes:
            issues.append({'kind': kind, 'id': row['id'], 'code': code})
    for identities in contractors.values():
        if len(identities) > 1:
            for identity in identities:
                issues.append({'kind': 'contractor', 'id': identity, 'code': 'POTENTIAL_DUPLICATE_IDENTITY',
                               'candidate_ids': [x for x in identities if x != identity]})
    return issues


def evaluate(ground_truth):
    true_positive = sum(row['predicted'] == row['expected'] and row['expected'] is not None for row in ground_truth)
    predicted = sum(row['predicted'] is not None for row in ground_truth)
    actual = sum(row['expected'] is not None for row in ground_truth)
    return {'sample_size': len(ground_truth), 'true_positive': true_positive,
            'precision': true_positive / predicted if predicted else None,
            'recall': true_positive / actual if actual else None,
            'accuracy': sum(row['predicted'] == row['expected'] for row in ground_truth) / len(ground_truth)
            if ground_truth else None}


def import_gcc_bus_roads(db, path, url):
    """Import the original GCC legacy bus-route table without inferring geometry."""
    from bs4 import BeautifulSoup

    path = Path(path)
    source = db.add_document(path, 'Greater Chennai Corporation', url)
    soup = BeautifulSoup(path.read_bytes(), 'html.parser')
    count = 0
    for row in soup.find_all('tr'):
        cells = [' '.join(cell.get_text(' ', strip=True).split())
                 for cell in row.find_all(['td', 'th'], recursive=False)]
        if len(cells) != 4 or not cells[0].isdigit() or not cells[2]:
            continue
        zone, division, name, length = cells
        identity = 'gcc-brr-' + hashlib.sha256(canonical([zone, division, name]).encode()).hexdigest()[:20]
        db.put('road', identity, {'name': name, 'zone_as_published': zone,
               'division_as_published': division, 'length_m': int(length) if length.isdigit() else None,
               'classification': 'BUS_ROUTE_ROAD', 'source_row': count + 1,
               'source_period': 'legacy inventory; publication date unconfirmed'},
               source, 'EXTRACTED')
        count += 1
    if not count:
        raise ValueError('No GCC bus-route road rows were found')
    return count


def import_osm_xml(db, path, url):
    from xml.etree import ElementTree

    path = Path(path)
    root = ElementTree.parse(path).getroot()
    if root.tag != 'osm':
        raise ValueError('Expected an OpenStreetMap XML file')
    source = db.add_document(path, 'OpenStreetMap contributors', url)
    nodes = {node.attrib['id']: [float(node.attrib['lon']), float(node.attrib['lat'])]
             for node in root.findall('node')}
    imported = skipped = 0
    for way in root.findall('way'):
        tags = {tag.attrib['k']: tag.attrib['v'] for tag in way.findall('tag')}
        if 'highway' not in tags:
            continue
        references = [node.attrib['ref'] for node in way.findall('nd')]
        if len(references) < 2 or any(ref not in nodes for ref in references):
            skipped += 1
            continue
        identity = 'way/' + way.attrib['id']
        db.put('osm', identity, {**tags, 'osm_way_id': way.attrib['id'],
               'osm_version': way.attrib.get('version'), 'node_ids': references,
               'geometry': [nodes[ref] for ref in references]}, source, 'EXTRACTED')
        imported += 1
    return {'imported': imported, 'skipped_incomplete_ways': skipped}


def import_gcc_projects(db, path, url, financial_year):
    """Extract completed-project listings; project titles alone establish no road coverage."""
    from bs4 import BeautifulSoup

    path = Path(path)
    source = db.add_document(path, 'Greater Chennai Corporation', url)
    soup = BeautifulSoup(path.read_bytes(), 'html.parser')
    count = 0
    for button in soup.select('.btn-popup[data-id]'):
        cells = button.find_parent('tr').find_all('td', recursive=False)
        if len(cells) < 4:
            continue
        zone, division, name = [' '.join(cell.get_text(' ', strip=True).split()) for cell in cells[:3]]
        estimate = button['data-id']
        db.put('project', 'gcc:' + estimate, {'name': name, 'zone': zone, 'division': division,
               'financial_year': financial_year, 'estimate_number': estimate, 'category': 'ROAD_WORKS',
               'project_status': 'COMPLETED_AS_LISTED', 'issuing_authority_id': 'gcc'},
               source, 'EXTRACTED')
        count += 1
    if not count and 'No Data Found' not in soup.get_text(' ', strip=True):
        raise ValueError('No completed projects found in saved GCC response')
    return count


def import_gcc_project_detail(db, path, url):
    from bs4 import BeautifulSoup

    path = Path(path)
    soup = BeautifulSoup(path.read_bytes(), 'html.parser')
    fields = {}
    for row in soup.find_all('tr'):
        cells = row.find_all(['th', 'td'], recursive=False)
        if len(cells) == 2:
            key, value = [' '.join(cell.get_text(' ', strip=True).split()) for cell in cells]
            fields[key] = value
    if not fields.get('Estimate Number') or not fields.get('Project Name'):
        raise ValueError('Incomplete GCC project detail')
    source = db.add_document(path, 'Greater Chennai Corporation', url)
    identity = 'gcc:' + fields['Estimate Number']
    existing = db.get('project', identity)
    data = existing['payload'] if existing else {}
    data = {**data, 'name': fields['Project Name'], 'estimate_number': fields['Estimate Number'],
            'zone': fields.get('Zone'), 'division': fields.get('Div'),
            'category': fields.get('Category'), 'subcategory': fields.get('Sub Category'),
            'issuing_authority_id': 'gcc', 'published_fields': fields,
            'detail_source_id': source, 'listing_source_id': existing['source_id'] if existing else None}
    from datetime import datetime
    for label, key in [('Estimate Date', 'estimate_date'), ('Completed Date', 'actual_completion_date')]:
        try:
            value = datetime.strptime(fields.get(label, ''), '%d-%m-%Y').date().isoformat()
        except ValueError:
            continue
        if existing and existing['payload'].get(key) not in (None, value):
            data.setdefault('date_discrepancies', {})[key] = [existing['payload'][key], value]
            data[key] = existing['payload'][key]
        else:
            data[key] = value
    data['published_detail_status'] = 'VERIFIED_PUBLICATION'
    # Preserve documented project scope and verification status when adding a supplemental source.
    db.put('project', identity, data, existing['source_id'] if existing else source, existing['status'] if existing else 'EXTRACTED')
    return identity


def import_gcc_contractor_history(db, path, url, verify_publication=False):
    """Preserve every estimate and work-order line, including multi-project contracts."""
    from collections import defaultdict
    from bs4 import BeautifulSoup
    from urllib.parse import urlparse, parse_qs
    from datetime import datetime

    if verify_publication and (urlparse(url).hostname != 'erp.chennaicorporation.gov.in' or not urlparse(url).path.endswith('/ContractorListDet.jsp')):
        raise ValueError('Verification requires the official GCC work-order history endpoint')
    status = 'VERIFIED' if verify_publication else 'EXTRACTED'
    query = parse_qs(urlparse(url).query)
    code = query.get('ContCode', [''])[0]
    name = query.get('ContName', [''])[0]
    if not code or not name:
        raise ValueError('Contractor history URL must identify published contractor code and name')
    path = Path(path)
    soup = BeautifulSoup(path.read_bytes(), 'html.parser')
    source = db.add_document(path, 'Greater Chennai Corporation', url)
    groups = defaultdict(list)
    for table in soup.find_all('table'):
        rows = table.find_all('tr')
        if not rows:
            continue
        headers = [' '.join(cell.get_text(' ', strip=True).split()) for cell in rows[0].find_all(['td', 'th'])]
        if 'Work Order Number' not in headers or 'Estimate Number' not in headers:
            continue
        for row in rows[1:]:
            values = [' '.join(cell.get_text(' ', strip=True).split()) for cell in row.find_all('td', recursive=False)]
            fields = dict(zip(headers, values))
            if len(values) == len(headers) and fields.get('Work Order Number') and fields not in groups[fields['Work Order Number']]:
                groups[fields['Work Order Number']].append(fields)
    if not groups:
        raise ValueError('No contractor work orders found in saved response')
    contractor = 'gcc:' + code
    records = [('contractor', contractor, {'name': name, 'gcc_contractor_code': code,
                'identity_scope': 'Published GCC contractor code and display name'}, source, status)]
    for order, entries in groups.items():
        contract = 'gcc:' + order
        project_ids = sorted({'gcc:' + fields['Estimate Number'] for fields in entries})
        for project in project_ids:
            fields = next(row for row in entries if 'gcc:' + row['Estimate Number'] == project)
            project_data = {'name': fields['Name of the Work'], 'estimate_number': fields['Estimate Number'],
                'category': 'ROAD_DEPARTMENT_WORK', 'issuing_authority_id': 'gcc',
                'jurisdiction_as_published': fields.get('Jurisdiction')}
            completed = fields.get('Work Completion date')
            if completed:
                try:
                    project_data['actual_completion_date'] = datetime.strptime(completed, '%d/%m/%Y').date().isoformat()
                except ValueError:
                    pass
            for label,key in [('Work Commencement date','actual_start_date'),('Expected Completion date','scheduled_completion_date')]:
                try:
                    project_data[key] = datetime.strptime(fields.get(label,''), '%d/%m/%Y').date().isoformat()
                except ValueError:
                    pass
            project_data['documented_work_order'] = order
            existing = db.get('project', project)
            if existing and existing['status'] == 'VERIFIED':
                project_data = project_data | existing['payload']
                project_data['work_order_history_source_id'] = source
                records.append(('project', project, project_data, existing['source_id'], 'VERIFIED'))
            else:
                records.append(('project', project, project_data, source, status))
        contract_data = {'project_ids': project_ids, 'contractor_id': contractor, 'work_order_number': order,
                         'issuer_id': 'gcc', 'published_lines': entries, 'maintenance_status': 'UNKNOWN'}
        award_data = {'project_ids': project_ids, 'contract_id': contract, 'contractor_id': contractor,
                      'role': 'EXECUTING', 'work_order_number': order, 'award_source_id': source}
        # A package may contain multiple estimates with different actual completion dates.
        for label,key in [('Work Commencement date','actual_start_date'),('Expected Completion date','scheduled_completion_date'),('Work Completion date','actual_completion_date')]:
            values = {r.get(label,'') for r in entries}
            if len(values) == 1:
                try:
                    contract_data[key] = datetime.strptime(values.pop(), '%d/%m/%Y').date().isoformat()
                except ValueError:
                    pass
        periods = {r.get('Contractor Period','') for r in entries}
        if len(periods) == 1 and next(iter(periods)).isdigit():
            contract_data['work_period_days_as_published'] = int(next(iter(periods)))
        values = {r.get('Tender Finalized Value For WO','') for r in entries}
        if len(values) == 1 and next(iter(values)):
            contract_data['accepted_value_inr'] = next(iter(values))
        if len(project_ids) == 1:
            contract_data['project_id'] = award_data['project_id'] = project_ids[0]
        records.extend([('contract', contract, contract_data, source, status),
                        ('award', contract, award_data, source, status)])
    checked = []
    for kind, identity, payload, evidence, record_status in records:
        existing = db.get(kind, identity)
        if existing and existing['status'] == 'CONFLICTED':
            record_status = 'CONFLICTED'
        if kind in {'contract','award'} and existing and existing['payload'].get('contractor_id') not in (None, payload.get('contractor_id')):
            record_status = 'CONFLICTED'
        checked.append((kind, identity, payload, evidence, record_status))
    db.put_many(checked)
    return sum(len(rows) for rows in groups.values())


def match_road_names(db):
    """Queue exact normalized name matches when the official inventory lacks geometry."""
    import re

    def normalized(name):
        return re.sub(r'[^\w]+', '', str(name).casefold())

    by_name = {}
    for row in db.search('road'):
        if row['status'] in {'REJECTED', 'EXPIRED'}:
            continue
        names = [row['payload'].get('name'), *row['payload'].get('alternative_names', [])]
        for name in names:
            if name:
                by_name.setdefault(normalized(name), {})[row['id']] = row
    count = 0
    for osm in db.search('osm'):
        name = osm['payload'].get('name')
        if not name or osm['status'] in {'REJECTED', 'EXPIRED'}:
            continue
        for road in by_name.get(normalized(name), {}).values():
            identity = f"road:{road['id']}:{osm['id']}"
            if db.get('match', identity) is None:
                db.put('match', identity, {'road_id': road['id'], 'osm_id': osm['id'],
                       'score': .35, 'criteria': {'name_similarity': 1.0, 'geometry_fraction': None,
                       'ward_match': None, 'zone_match': None}, 'official_source_id': road['source_id'],
                       'osm_source_id': osm['source_id']}, osm['source_id'], 'PENDING_REVIEW')
            count += 1
    return count
