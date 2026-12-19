"""Import official Greater Chennai Corporation GIS layers with source-level provenance."""
import json
from pathlib import Path

from .core import lines

GCC = 'Greater Chennai Corporation'
ROAD_CLASSES = {
    'Interior': 'INTERIOR_ROAD',
    'BRR': 'BUS_ROUTE_ROAD',
    'Highways': 'HIGHWAY_UNSPECIFIED',
    'Private': 'PRIVATE_ROAD',
    'TNRDC': 'OTHER_AGENCY_ROAD',
    'MRTS': 'OTHER_AGENCY_ROAD',
}


def collection(path):
    result = json.loads(Path(path).read_bytes())
    if result.get('type') != 'FeatureCollection' or not isinstance(result.get('features'), list):
        raise ValueError('Expected a GCC GIS GeoJSON FeatureCollection')
    return result['features']


def import_road_page(db, path, url):
    features = collection(path)
    source = db.add_document(path, GCC, url)
    records = []
    for feature in features:
        props = feature['properties']
        road_id = 'gcc-road:' + str(props['road_id'])
        geometry = feature['geometry']
        parts = lines(geometry)
        if not parts:
            raise ValueError(f'Missing geometry for {road_id}')
        data = {
            'name': props.get('road_name'), 'official_road_id': str(props['road_id']),
            'gis_id': props.get('gis_id'), 'objectid': props['objectid'],
            'classification': ROAD_CLASSES.get(props.get('type'), 'UNKNOWN'),
            'type_as_published': props.get('type'), 'source_department': props.get('department'),
            'zone': props.get('new_zone'), 'ward': props.get('new_ward'),
            'division': props.get('new_ward'), 'area_name': props.get('area_name'),
            'locality': props.get('locality'), 'length_m': props.get('Shape__Length') or props.get('first_length_of_the_road_in_met'),
            'width_m_as_published': props.get('first_average_width_of_the_road'),
            'geometry': geometry, 'source_feature_id': props['objectid'],
            'source_fields': props, 'verification_basis': 'Official GCC published EDP_Roads_2025 GIS feature',
        }
        records.append(('road', road_id, data, source, 'VERIFIED'))
        for part_number, part in enumerate(parts, 1):
            segment_id = f'{road_id}:{part_number}'
            segment = {key: value for key, value in data.items() if key not in {'geometry', 'source_fields'}}
            segment.update(road_id=road_id, geometry=part, start=part[0], end=part[-1])
            if props.get('type') in {'BRR', 'Interior'} and props.get('department') != 'Demolished':
                segment['candidate_maintenance_authority_id'] = 'gcc'
            if props.get('type') == 'Private':
                segment['ownership_classification'] = 'PRIVATE'
            records.append(('segment', segment_id, segment, source, 'VERIFIED'))
    db.put_many(records)
    return len(features)


def import_boundaries(db, path, url, kind):
    if kind not in {'ward', 'zone'}:
        raise ValueError('Boundary kind must be ward or zone')
    features = collection(path)
    source = db.add_document(path, GCC, url)
    records = []
    for feature in features:
        p = feature['properties']
        if kind == 'ward':
            code = str(p['pro_ward_n'])
            data = {'ward': code, 'zone': str(p['pro_z_no'])}
        else:
            code = str(p['zone_label']).strip() or 'unlabelled-' + str(p['objectid'])
            data = {'zone': code, 'name': p.get('name_of_th'), 'region': p.get('region')}
        data.update(boundary_kind=kind, geometry=feature['geometry'], source_fields=p)
        records.append(('boundary', f'gcc-{kind}:{code}', data, source, 'VERIFIED'))
    db.put_many(records)
    return len(records)


def import_snapshot(db, directory):
    directory = Path(directory)
    manifest = json.loads((directory / 'manifest.json').read_text())
    output = {}
    for entry in manifest:
        path = directory / entry['filename']
        if entry['filename'].startswith('roads-'):
            count = import_road_page(db, path, entry['url'])
        else:
            count = import_boundaries(db, path, entry['url'], 'ward' if entry['filename'] == 'wards.geojson' else 'zone')
        if count != entry['count']:
            raise ValueError(f"Count mismatch for {path}")
        output[entry['filename']] = count
    return output


def verify_bus_route_authority(db, path, url, department_source_id):
    """Corroborate listed BRR jurisdiction against independent GCC road inventory."""
    from collections import defaultdict
    from bs4 import BeautifulSoup
    import re

    if not db.has_document(department_source_id) or not db.verified('authority', 'gcc'):
        raise ValueError('GCC authority and departmental evidence are required')
    romans = ['', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII', 'XIII', 'XIV', 'XV']

    def norm(name):
        return re.sub(r'[^\w]+', '', str(name).casefold())

    path = Path(path)
    source = db.add_document(path, GCC, url)
    lookup = defaultdict(list)
    listed = 0
    for row in BeautifulSoup(path.read_bytes(), 'html.parser').find_all('tr'):
        cells = [' '.join(cell.get_text(' ', strip=True).split())
                 for cell in row.find_all(['td', 'th'], recursive=False)]
        if len(cells) != 5 or not cells[0].isdigit() or cells[1] not in romans:
            continue
        number, zone, wards, name, length = cells
        listed += 1
        for ward in re.findall(r'\d+', wards):
            lookup[(norm(name), romans.index(zone), int(ward))].append(
                {'serial': number, 'zone': zone, 'wards_as_published': wards, 'name': name, 'length_m': length})
    records = []
    roads = set()
    for row in db.search('segment'):
        p = row['payload']
        if p.get('type_as_published') != 'BRR' or row['status'] != 'VERIFIED' or p.get('source_department') == 'Demolished':
            continue
        try:
            key = (norm(p.get('name')), int(p['zone']), int(p['ward']))
        except (ValueError, KeyError, TypeError):
            continue
        matches = lookup.get(key)
        if not matches:
            continue
        data = p | {'maintenance_authority_id': 'gcc', 'authority_status': 'VERIFIED',
                    'authority_source_ids': [source, department_source_id],
                    'authority_basis': 'Official GCC bus-route inventory name, ward and zone correspondence',
                    'brr_list_matches': matches}
        records.append(('segment', row['id'], data, row['source_id'], 'VERIFIED'))
        roads.add(p.get('road_id', row['id']))
    db.put_many(records)
    return {'listed_roads': listed, 'verified_roads': len(roads), 'verified_segments': len(records)}


def match_project_roads(db):
    """Queue name-plus-ward project associations for documentary scope review."""
    import re
    from collections import defaultdict

    def words(value):
        tokens = re.findall(r'\w+', str(value).casefold())
        # Ordinal suffixes are inconsistently transcribed in project listings
        # (for example, "6nd"). Compare the numbered ordinal, while retaining
        # all other words as exact tokens.
        tokens = [re.sub(r'^(\d+)(?:st|nd|rd|th)$', r'\1', token) for token in tokens]
        return ' '.join(tokens)

    by_ward = defaultdict(list)
    for road in db.search('road'):
        p = road['payload']
        if road['status'] == 'VERIFIED' and p.get('ward') and p.get('name'):
            by_ward[str(p['ward']).lstrip('0')].append(road)
    matches = []
    for project in db.search('project'):
        p = project['payload']
        ward = p.get('division')
        if not ward:
            jurisdiction = p.get('jurisdiction_as_published') or ''
            if re.fullmatch(r'N\d+', jurisdiction):
                ward = jurisdiction[1:]
        if not ward:
            continue
        title = ' ' + words(p.get('name')) + ' '
        # Junction names after an explicit scope boundary describe endpoints, not the road being worked on.
        target = re.split(r'\bfrom\s+(?:the\s+)?(?:junction|jn|junc|km)\b', title, maxsplit=1)[0].rstrip() + ' '
        for road in by_ward.get(str(ward).lstrip('0'), []):
            name = words(road['payload']['name'])
            if len(name) < 5 or ' ' + name + ' ' not in title:
                continue
            identity = f"project:{project['id']}:{road['id']}"
            prior = db.get('match', identity)
            if ' ' + name + ' ' not in target:
                if prior and prior['status'] == 'PENDING_REVIEW':
                    data = prior['payload'] | {'reviewer_notes': 'Endpoint-only mention in work title; road scope not established.'}
                    matches.append(('match', identity, data, prior['source_id'], 'EXPIRED'))
                continue
            if prior:
                continue
            data = {'match_type': 'PROJECT_ROAD', 'project_id': project['id'], 'road_id': road['id'],
                    'criteria': {'normalized_name_in_title': True, 'ward_match': True},
                    'project_source_id': project['source_id'], 'road_source_id': road['source_id'],
                    'reviewer_notes': 'Candidate only; verify work package limits, contract and dates.'}
            matches.append(('match', identity, data, project['source_id'], 'PENDING_REVIEW'))
    db.put_many(matches)
    return sum(record[-1] == 'PENDING_REVIEW' for record in matches)


def verify_municipal_jurisdiction(db, department_path, url):
    """Confirm municipal complaint routing from official GIS classification and GCC's remit."""
    from bs4 import BeautifulSoup

    path=Path(department_path)
    text=' '.join(BeautifulSoup(path.read_bytes(),'html.parser').get_text(' ',strip=True).casefold().split())
    if 'greater chennai corporation maintains' not in text or 'bus route roads' not in text or 'interior roads' not in text:
        raise ValueError('Official road-department remit must document both road categories')
    if not db.verified('authority','gcc'):
        raise ValueError('GCC authority requires verification')
    source=db.add_document(path,GCC,url)
    records=[]
    roads=set()
    count=0
    rows=db.conn.execute("""SELECT * FROM records WHERE kind='segment' AND status='VERIFIED'
        AND json_extract(payload,'$.type_as_published') IN ('Interior','BRR')
        AND json_extract(payload,'$.source_department') NOT IN ('Demolished','Private')
        AND json_extract(payload,'$.maintenance_authority_id') IS NULL""").fetchall()
    for raw in rows:
        row=db.decode(raw);p=row['payload']
        # The agency's published municipal classification and stated maintenance remit
        # establish the recipient. Preserve the unexpanded department code and ownership unknown.
        if p.get('source_department') not in {'E/R','E','R'}:
            continue
        data=p|{'maintenance_authority_id':'gcc','authority_status':'VERIFIED',
            'authority_source_ids':[source],
            'authority_basis':'Published GCC GIS municipal Interior/BRR classification corroborated by Road Department maintenance remit',
            'authority_verification_scope':'Municipal maintenance complaint routing; individual construction and contract obligations require separate verification'}
        records.append(('segment',row['id'],data,row['source_id'],'VERIFIED'))
        roads.add(p.get('road_id'))
        count+=1
        if len(records)>=2000:
            db.put_many(records);records.clear()
    if records:
        db.put_many(records)
    return {'new_verified_segments':count,'new_verified_road_ids':len(roads)}


def verify_municipal_vesting(db, path):
    """Corroborate statutory municipal street vesting; cadastral title is separate."""
    from PyPDF2 import PdfReader

    source_url = 'https://www.tnurbantree.tn.gov.in/wp-content/uploads/2023/07/Act-2023.pdf'
    text = ' '.join(PdfReader(str(path)).pages[89].extract_text().casefold().split())
    required = ('vesting of public streets', 'shall vest in that municipality', 'state government or the central government',
                'the municipality shall maintain all public streets')
    if not all(phrase in text for phrase in required) or not db.verified('authority', 'gcc'):
        raise ValueError('Official municipal vesting and authority evidence required')
    source = db.add_document(path, 'Tamil Nadu Municipal Administration Department', source_url)
    records = []
    count = 0
    for raw in db.conn.execute("""SELECT * FROM records WHERE kind='segment' AND status='VERIFIED'
        AND json_extract(payload,'$.maintenance_authority_id')='gcc'
        AND json_extract(payload,'$.authority_status')='VERIFIED'
        AND json_extract(payload,'$.type_as_published') IN ('Interior','BRR')
        AND json_extract(payload,'$.source_department') IN ('E/R','E','R')
        AND json_extract(payload,'$.ownership_authority_id') IS NULL""").fetchall():
        row = db.decode(raw)
        payload = row['payload'] | {
            'ownership_authority_id': 'gcc', 'ownership_status': 'CORROBORATED_STATUTORY_VESTING',
            'ownership_classification': 'MUNICIPAL_PUBLIC_STREET', 'ownership_source_ids': [source, row['source_id']],
            'ownership_basis': 'Section 118 of Tamil Nadu Urban Local Bodies Act and official GCC municipal road classification. State/Central property and withdrawals from municipal control are exceptions; individual parcel title has not been checked.',
            'ownership_source_page': 90,
            'public_maintenance_duty': 'Section 118(3) provides municipal maintenance duty for public streets vested in the municipality.',
            'maintenance_duty_source_id': source}
        records.append(('segment', row['id'], payload, row['source_id'], 'VERIFIED'))
        count += 1
        if len(records) >= 2000:
            db.put_many(records); records.clear()
    if records:
        db.put_many(records)
    return {'corroborated_municipal_vesting_segments': count, 'source_id': source}


def corroborate_state_highways(db, path):
    """Use declared government routes, GCC highway classification and aligned OSM route refs."""
    import re
    from PyPDF2 import PdfReader
    reader = PdfReader(str(path))
    pages = {i + 1: ' '.join(reader.pages[i].extract_text().split()) for i in (0, 1, 3, 4)}
    if 'List of Government Roads under the Tamil Nadu Highways Act' not in pages[1]:
        raise ValueError('Expected 2023 government highway declaration')
    # Restrict to routes declared over the city or starting at zero; exclude known overlapping concessions.
    rules = {
        'SH2': (2, 'Inner Ring Road (SH-2)', 'Inner Ring Road', 0, 25.2, ('inner ring road', 'jawaharlal nehru road', '100 feets road', '200 feets ring road', '200 ft road ring road', '200 feet road ring road')),
        'SH2A': (2, 'Southern Sector of Inner Ring Road (SH- 2A)', 'Southern Sector Inner Ring Road', 0, 5, ('inner ring road',)),
        'SH109': (2, 'Pallavaram-Thoraipakkam Road (SH-109)', 'Pallavaram–Thoraipakkam Road', 0, 10.62, ('radial road', 'pallavaram thoraipakkam')),
        'SH48A': (2, 'Mount Medavakkam Road (SH -48A)', 'Mount Medavakkam Road', 0, 9.1, ('medavakkam main road',)),
        'SH48B': (2, 'Taramani Link Road (SH -48B)', 'Taramani Link Road', 0, 3.63, ('taramani', 'tharamani')),
        'SH48C': (2, 'Velachery byepass Road (SH -48C)', 'Velachery Bypass Road', 0, 1.9, ('100 feet bypass road', '100ft road velachery', 'velachery bypass')),
        'SH111': (4, 'Madhavaram- Red Hills Road (SH 111)', 'Madhavaram–Red Hills Road', 0, 9.6, ('mrh road', 'm.r.h.road', 'madhavaram to redhills')),
        'SHU86': (2, 'Grand Western Trunk Road (NH-4) (SHU-86)', 'Grand Western Trunk Road', 0, 13.8, ('evr', 'e.v.r', 'poonamallee highway', 'poonamallee high way', 'poovai high road')),
        'SHU88': (2, 'Grand Southern Trunk Road (NH-45) (SHU-88)', 'Grand Southern Trunk Road', 0, 28, ('anna salai', 'gst road', 'g.s.t. road')),
    }
    normalize = lambda value: re.sub(r'[^a-z0-9]', '', str(value).casefold())
    for ref, (page, phrase, *_rest) in rules.items():
        if normalize(phrase) not in normalize(pages[page]):
            raise ValueError(f'Gazette route missing: {ref}')
    source = db.add_document(path, 'Tamil Nadu Highways and Minor Ports Department',
        'https://stationeryprinting.tn.gov.in/gazette/2023/37_II_2_A_Sup_2023.pdf', '2023-09-13')
    if not db.verified('authority', 'tn-highways'):
        raise ValueError('State highways authority must be verified')
    rule_refs = {normalize(ref): ref for ref in rules}
    records = []; counts = {}
    for row in db.search('segment'):
        p = row['payload']; name = str(p.get('name','')).casefold()
        if row['status'] != 'VERIFIED' or p.get('type_as_published') != 'Highways' or p.get('ownership_authority_id') or p.get('maintenance_authority_id'):
            continue
        matches = db.conn.execute("""SELECT * FROM records WHERE kind='match' AND json_extract(payload,'$.segment_id')=?
            AND json_extract(payload,'$.osm_id') IS NOT NULL AND status NOT IN ('REJECTED','EXPIRED','CONFLICTED')""", (row['id'],))
        corroborated = {}
        for raw in matches:
            m = db.decode(raw)['payload']; c = m.get('criteria', {})
            if c.get('geometry_fraction',0)<.6 or c.get('direction_alignment',0)<.75 or c.get('distance_m',999)>8:
                continue
            way = db.get('osm', m['osm_id'])
            if not way or way['status'] in {'CONFLICTED','REJECTED','EXPIRED'}:
                continue
            ref = rule_refs.get(normalize(way['payload'].get('ref')))
            if ref and any(alias in name for alias in rules[ref][5]):
                corroborated.setdefault(ref, []).append(way)
        if len(corroborated) != 1:
            continue
        ref, ways = next(iter(corroborated.items())); page, _, route, start, end, _ = rules[ref]
        evidence = sorted({source, row['source_id'], *[w['source_id'] for w in ways]})
        data = p | {'ownership_authority_id':'tn-highways', 'ownership_status':'CORROBORATED_GOVERNMENT_HIGHWAY',
            'ownership_classification':'DECLARED_GOVERNMENT_HIGHWAY', 'ownership_source_ids':evidence,
            'ownership_basis':f'2023 gazette lists {route} ({ref}) as a government highway; GCC classification and aligned OSM route reference corroborate this segment. Individual parcel title and subsequent transfer orders remain unverified.',
            'ownership_source_page':page, 'declared_highway_ref':ref, 'declared_highway_chainage_km':[start,end],
            'candidate_maintenance_authority_id':'tn-highways', 'authority_basis':'Declared government highway; current segment-level maintenance delegation requires confirmation',
            'authority_source_ids':evidence, 'highway_osm_refs':[w['id'] for w in ways]}
        records.append(('segment',row['id'],data,row['source_id'],'VERIFIED')); counts[ref]=counts.get(ref,0)+1
    db.put_many(records)
    return {'corroborated_government_highway_segments':len(records),'by_route':counts,'source_id':source}
