"""Stream public OSM extracts with full way geometry and source provenance."""
from pathlib import Path


def import_osm_extract(db, path, url, bounds, batch_size=1000):
    import osmium

    west, south, east, north = bounds
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError('Invalid extract bounds (west, south, east, north)')
    path = Path(path)
    source = db.add_document(path, 'OpenStreetMap contributors (public OSM extract)', url)

    class HighwayHandler(osmium.SimpleHandler):
        def __init__(self):
            super().__init__()
            self.records = []
            self.imported = self.skipped = self.incomplete = 0

        def flush(self):
            if self.records:
                db.put_many(self.records)
                self.records.clear()

        def way(self, way):
            if 'highway' not in way.tags:
                return
            if not all(node.location.valid() for node in way.nodes):
                self.incomplete += 1
                return
            coordinates = [[node.lon, node.lat] for node in way.nodes]
            if len(coordinates) < 2:
                return
            xs, ys = zip(*coordinates)
            if max(xs) < west or min(xs) > east or max(ys) < south or min(ys) > north:
                return
            identity = f'way/{way.id}'
            old = db.get('osm', identity)
            if old and str(old['payload'].get('osm_version', '')).isdigit():
                if int(old['payload']['osm_version']) > way.version:
                    self.skipped += 1
                    return
            payload = dict(way.tags) | {
                'osm_way_id': str(way.id), 'osm_version': str(way.version),
                'node_ids': [str(node.ref) for node in way.nodes],
                'geometry': coordinates,
            }
            self.records.append(('osm', identity, payload, source, 'EXTRACTED'))
            self.imported += 1
            if len(self.records) >= batch_size:
                self.flush()

    handler = HighwayHandler()
    handler.apply_file(str(path), locations=True, idx='flex_mem')
    handler.flush()
    return {'imported': handler.imported, 'newer_local_versions_preserved': handler.skipped,
            'incomplete_highway_ways_in_input': handler.incomplete, 'bounds': list(bounds), 'source_id': source}


def official_bounds(db, buffer_degrees=.005):
    row = db.conn.execute("""
        SELECT min(minx),min(miny),max(maxx),max(maxy)
        FROM spatial JOIN records USING(rowid) WHERE kind='segment'
    """).fetchone()
    if row[0] is None:
        raise ValueError('Import an official road inventory first')
    west, south, east, north = row
    return west-buffer_degrees, south-buffer_degrees, east+buffer_degrees, north+buffer_degrees


def _name(value):
    import re
    words = re.findall(r'\w+', str(value or '').casefold())
    aliases = {'rd': 'road', 'st': 'street', 'ave': 'avenue', 'extn': 'extension'}
    return ' '.join(aliases.get(word, word) for word in words)


def _sample(line, interval=12):
    import math
    result = []
    for a, b in zip(line, line[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if not length:
            continue
        count = max(1, math.ceil(length / interval))
        for i in range(count):
            fraction = (i + .5) / count
            result.append((a[0]+dx*fraction, a[1]+dy*fraction, dx/length, dy/length, length/count))
    return result


def _compare(samples, line, radius):
    import math
    edges = []
    for a, b in zip(line, line[1:]):
        dx, dy = b[0]-a[0], b[1]-a[1]
        length = math.hypot(dx, dy)
        if length:
            edges.append((a[0],a[1],dx,dy,length))
    covered = aligned = total = 0.0
    closest = float('inf')
    for x,y,ux,uy,weight in samples:
        total += weight
        best = float('inf')
        direction = 0
        for ax,ay,dx,dy,length in edges:
            fraction = max(0,min(1,((x-ax)*dx+(y-ay)*dy)/(length*length)))
            meters = math.hypot(x-ax-fraction*dx,y-ay-fraction*dy)
            if meters < best:
                best = meters
                direction = abs(ux*dx/length + uy*dy/length)
        closest = min(closest,best)
        if best <= radius:
            covered += weight
            aligned += direction * weight
    return (covered / total if total else 0, aligned / covered if covered else 0, closest)


def match_citywide(db, radius=20, limit=None, workers=1):
    """Match disjoint groups of road segments, with SQLite serializing batch writes."""
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context

    if workers < 1 or radius <= 0 or (limit is not None and limit < 0):
        raise ValueError('Workers and radius must be positive; limit must be nonnegative')
    ids = [row[0] for row in db.conn.execute("SELECT id FROM records WHERE kind='segment' AND status='VERIFIED' ORDER BY id")]
    if limit is not None:
        ids = ids[:limit]
    if workers == 1 or len(ids) < 2:
        return _match_batch(db, ids, radius)
    workers = min(workers, len(ids))
    groups = [ids[index::workers] for index in range(workers)]
    with ProcessPoolExecutor(max_workers=workers, mp_context=get_context('spawn')) as pool:
        results = pool.map(_match_worker, [(db.path.resolve(), group, radius) for group in groups])
        totals = None
        for result in results:
            totals = result if totals is None else {key: totals[key] + result[key] for key in totals}
    return totals


def _match_worker(args):
    from .core import Registry

    path, ids, radius = args
    db = Registry(path)
    try:
        return _match_batch(db, ids, radius)
    finally:
        db.close()


def _match_batch(db, ids, radius):
    import math
    from difflib import SequenceMatcher
    from .core import lines

    records = []
    stats = {'segments_processed':0,'unmatched':0,'single_candidate':0,'multiple_candidates':0,'candidate_pairs':0}
    for identity in ids:
        segment = db.get('segment', identity)
        p = segment['payload']
        shape = lines(p['geometry'])
        coords = [point for line in shape for point in line]
        xs, ys = zip(*coords)
        lon0, lat0 = coords[0]
        sx = 111320 * math.cos(math.radians(lat0))
        sy = 110574

        def project(line):
            return [((x-lon0)*sx,(y-lat0)*sy) for x,y in line]

        samples = [sample for line in shape for sample in _sample(project(line))]
        candidates = db.conn.execute("""
            SELECT records.* FROM spatial CROSS JOIN records ON records.rowid=spatial.rowid
            WHERE kind='osm' AND minx<=? AND maxx>=? AND miny<=? AND maxy>=?
                AND status IN ('EXTRACTED','VERIFIED','PENDING_REVIEW')
            """,(max(xs)+radius/sx,min(xs)-radius/sx,max(ys)+radius/sy,min(ys)-radius/sy))
        ranked = []
        if not p.get('name') and p.get('road_id'):
            road = db.get('road', p['road_id'])
            official_name = _name(road['payload'].get('name')) if road else ''
        else:
            official_name = _name(p.get('name'))
        for raw in candidates:
            row = db.decode(raw)
            osm = row['payload']
            osm_lines = lines(osm['geometry'])
            comparisons = [_compare(samples,project(line),radius) for line in osm_lines]
            fraction, alignment, closest = max(comparisons, key=lambda v: (v[0],v[1],-v[2]))
            if fraction < .12 or alignment < .35:
                continue
            names = [_name(osm.get(key)) for key in ('name','name:en','name:ta','alt_name','official_name')]
            name_score = max((SequenceMatcher(None,official_name,name).ratio() for name in names if name and official_name),default=0)
            highway = osm.get('highway') or ''
            classification = p.get('classification')
            compatibility = (1 if classification == 'INTERIOR_ROAD' and highway in {'residential','living_street','unclassified','service'}
                or classification == 'BUS_ROUTE_ROAD' and highway in {'primary','secondary','tertiary','trunk','primary_link','secondary_link','tertiary_link','unclassified'}
                or classification == 'HIGHWAY_UNSPECIFIED' and highway in {'motorway','trunk','primary','motorway_link','trunk_link'}
                else 0)
            ward = (int(str(p.get('ward') or '0')) == int(str(osm['ward']))) if str(osm.get('ward','')).isdigit() else None
            zone = (int(str(p.get('zone') or '0')) == int(str(osm['zone']))) if str(osm.get('zone','')).isdigit() else None
            distance_quality = max(0, 1-closest/radius)
            score = round(.35*fraction+.20*alignment+.12*distance_quality+.28*name_score+.05*compatibility,3)
            data = {'match_type':'OSM_GEOMETRY','segment_id':identity,'road_id':p.get('road_id'),'osm_id':row['id'],
                    'score':score,'criteria':{'geometry_fraction':round(fraction,3),'direction_alignment':round(alignment,3),
                    'name_similarity':round(name_score,3),'class_compatibility':compatibility,'distance_m':round(closest,2),
                    'ward_match':ward,'zone_match':zone},'official_source_id':segment['source_id'],
                    'osm_source_id':row['source_id']}
            ranked.append((score, data, row['source_id']))
        ranked.sort(key=lambda x:(-x[0],x[1]['osm_id']))
        # Retain every plausible overlapping candidate, including one-to-many portions.
        shortlisted = [item for item in ranked if item[0] >= .30]
        for score,data,source in shortlisted:
            match_id = f"{identity}:{data['osm_id']}"
            prior = db.get('match',match_id)
            if not prior or prior['status'] in {'PENDING_REVIEW','EXTRACTED','UNVERIFIED'}:
                records.append(('match',match_id,data,source,'PENDING_REVIEW'))
        outcome = 'UNMATCHED' if not shortlisted else 'SINGLE_CANDIDATE' if len(shortlisted)==1 else 'MULTIPLE_CANDIDATES'
        stats[outcome.lower()] += 1
        stats['candidate_pairs'] += len(shortlisted)
        stats['segments_processed'] += 1
        summary = {'match_type':'OSM_SEARCH','segment_id':identity,'road_id':p.get('road_id'),
                   'outcome':outcome,'candidate_count':len(shortlisted),
                   'candidate_ids':[item[1]['osm_id'] for item in shortlisted],
                   'radius_m':radius}
        records.append(('match',f'osm-search:{identity}',summary,segment['source_id'],'PENDING_REVIEW'))
        if len(records)>=1000:
            db.put_many(records, preserve_reviewed_matches=True)
            records.clear()
        if stats['segments_processed'] % 5000 == 0:
            print(f"OSM cross-reference: {stats['segments_processed']}/{len(ids)} segments",flush=True)
    if records:
        db.put_many(records, preserve_reviewed_matches=True)
    return stats


def names_compatible(left, right):
    """Treat numbered street-name disagreements as material even when text is similar."""
    import re
    from difflib import SequenceMatcher

    left, right = _name(left), _name(right)
    if not left or not right:
        return None
    numbers_left = re.findall(r'\b\d+',left)
    numbers_right = re.findall(r'\b\d+',right)
    if numbers_left and numbers_right and numbers_left != numbers_right:
        return False
    return left in right or right in left or SequenceMatcher(None,left,right).ratio() >= .67


def alignment_at(point, first, second):
    """Compare tangent direction of the nearest edges, independent of travel direction."""
    import math
    from .core import lines

    def nearest_direction(geometry):
        lon,lat=point
        sx=111320*math.cos(math.radians(lat));sy=110574
        best=(float('inf'),0,0)
        for line in lines(geometry):
            for a,b in zip(line,line[1:]):
                ax,ay=(a[0]-lon)*sx,(a[1]-lat)*sy
                dx,dy=(b[0]-a[0])*sx,(b[1]-a[1])*sy
                length=math.hypot(dx,dy)
                if not length:continue
                t=max(0,min(1,-(ax*dx+ay*dy)/(length*length)))
                distance=math.hypot(ax+t*dx,ay+t*dy)
                if distance<best[0]:best=(distance,dx/length,dy/length)
        return best[1:]
    ax,ay=nearest_direction(first);bx,by=nearest_direction(second)
    return abs(ax*bx+ay*by)
