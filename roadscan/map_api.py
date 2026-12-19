"""Read-only map views of the registry, preserving evidence and review states."""
from .core import lines


def simplify_line(line, tolerance=.00002):
    """Retain endpoints and bends within roughly two metres for visual rendering."""
    keep = {0, len(line) - 1}
    pending = [(0, len(line) - 1)]
    while pending:
        first, last = pending.pop()
        if last <= first + 1:
            continue
        ax, ay = line[first]; bx, by = line[last]
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        best, index = tolerance * tolerance, None
        for i in range(first + 1, last):
            x, y = line[i]
            t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / length)) if length else 0
            distance = (x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2
            if distance > best:
                best, index = distance, i
        if index is not None:
            keep.add(index)
            pending.extend(((first, index), (index, last)))
    return [line[i] for i in sorted(keep)]


def map_segments(db, kind='segment', simplified=False):
    features = []
    for row in db.conn.execute("SELECT * FROM records WHERE kind=? AND status NOT IN ('REJECTED','EXPIRED') ORDER BY id", (kind,)):
        record = db.decode(row)
        p = record['payload']
        geometry = lines(p.get('geometry'))
        if geometry:
            if simplified:
                geometry = [simplify_line(line) for line in geometry]
            features.append([record['id'], p.get('name') or p.get('name:en') or p.get('name:ta') or 'Unnamed road', p.get('zone'), p.get('ward'),
                             p.get('maintenance_authority_id') if p.get('authority_status') == 'VERIFIED' else None,
                             record['status'], [[[round(x, 6), round(y, 6)] for x, y in line] for line in geometry]])
    return features


def segment_details(db, identity):
    segment = db.get('segment', identity)
    if not segment:
        return None
    p = segment['payload']
    road = db.get('road', p.get('road_id'))
    matches = [db.decode(row) for row in db.conn.execute("""SELECT * FROM records WHERE kind='match'
        AND (json_extract(payload,'$.segment_id')=? OR json_extract(payload,'$.road_id')=?
        AND json_extract(payload,'$.match_type')='PROJECT_ROAD') ORDER BY id""", (identity, p.get('road_id')))]
    assignments = [db.decode(row) for row in db.conn.execute("""SELECT * FROM records WHERE kind='assignment'
        AND json_extract(payload,'$.segment_id')=? ORDER BY id""", (identity,))]
    project_ids = {r['payload'].get('project_id') for r in assignments + matches if r['status'] not in {'REJECTED','EXPIRED','CONFLICTED'}}
    project_ids.update(row[0] for row in db.conn.execute("""SELECT records.id FROM records,
        json_each(json_extract(payload,'$.segment_ids')) AS scope WHERE kind='project' AND scope.value=?""", (identity,)))
    project_ids.discard(None)
    related = {'projects': [], 'contracts': [], 'awards': [], 'contractors': [], 'obligations': [], 'tenders': []}
    for project_id in sorted(project_ids):
        project = db.get('project', project_id)
        if project:
            related['projects'].append(project)
    related_ids = project_ids | {r['payload'].get('contract_id') for r in assignments} | {r['payload'].get('award_id') for r in assignments}
    related_ids.discard(None)
    for kind in ('contract', 'award', 'obligation', 'tender'):
        for record in db.search(kind):
            payload = record['payload']
            linked = set(payload.get('project_ids') or []) | {payload.get('project_id'), payload.get('contract_id'), record['id']}
            if linked & related_ids:
                related[kind + 's'].append(record)
                related_ids.update(x for x in (record['id'], payload.get('tender_id')) if x)
    contractor_ids = {r['payload'].get('contractor_id') for r in assignments + related['contracts'] + related['awards']}
    for contractor_id in sorted(x for x in contractor_ids if x):
        record = db.get('contractor', contractor_id)
        if record:
            related['contractors'].append(record)
    authorities = [db.get('authority', x) for x in sorted({p.get('maintenance_authority_id'),
        p.get('candidate_maintenance_authority_id'), p.get('ownership_authority_id')} - {None})]
    osm_ids = {r['payload'].get('osm_id') for r in matches} - {None}
    osm_ways = [db.get('osm', identity) for identity in sorted(osm_ids)]
    result = {'segment': segment, 'road': road, 'authorities': [r for r in authorities if r],
              'osm_ways': [r for r in osm_ways if r], 'matches': matches, 'assignments': assignments, **related}
    source_ids = set()
    for value in result.values():
        for record in value if isinstance(value, list) else [value]:
            if not record:
                continue
            source_ids.add(record.get('source_id'))
            for key, item in record['payload'].items():
                if key.endswith('_source_ids') and isinstance(item, list):
                    source_ids.update(x for x in item if isinstance(x, str))
                elif key.endswith('_source_id') and isinstance(item, str):
                    source_ids.add(item)
            for obligation in record['payload'].get('obligations', []):
                source_ids.add(obligation.get('source_id'))
                source_ids.update(obligation.get('supporting_source_ids', []))
    result['sources'] = [entry for key in sorted(x for x in source_ids if x)
                         if (entry := db.document_metadata(key))]
    return result


def map_zones(db):
    return [{'name': r['payload'].get('name'), 'zone': r['payload'].get('zone'),
             'geometry': r['payload'].get('geometry')} for r in db.search('boundary')
             if r['status'] == 'VERIFIED' and r['payload'].get('boundary_kind') == 'zone']


def osm_details(db, identity):
    way = db.get('osm', identity)
    if not way:
        return None
    matches = [db.decode(row) for row in db.conn.execute("""SELECT * FROM records WHERE kind='match'
        AND json_extract(payload,'$.osm_id')=? ORDER BY id""", (identity,))]
    official_segments = []
    for match in matches:
        segment = db.get('segment', match['payload'].get('segment_id'))
        if not segment:
            continue
        p = segment['payload']
        authority = db.verified('authority', p.get('maintenance_authority_id')) if p.get('authority_status') == 'VERIFIED' else None
        owner = db.get('authority', p.get('ownership_authority_id'))
        official_segments.append({'id': segment['id'], 'name': p.get('name'), 'match_status': match['status'],
            'maintenance_authority': authority['payload']['name'] if authority else None,
            'ownership_authority': owner['payload']['name'] if owner else None, 'ownership_status': p.get('ownership_status')})
    sources = {way['source_id']} | {r['source_id'] for r in matches}
    sources.update(r['payload'].get('official_source_id') for r in matches)
    return {'way': way, 'matches': matches, 'official_segments': official_segments, 'sources': [entry for key in sorted(x for x in sources if x)
        if (entry := db.document_metadata(key))]}
