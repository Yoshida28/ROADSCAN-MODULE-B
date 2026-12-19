"""Local, provenance-first road responsibility registry."""
import hashlib
import json
import math
import sqlite3
import uuid
from datetime import datetime, timezone, date
from pathlib import Path

STATUSES = {'UNVERIFIED', 'EXTRACTED', 'PENDING_REVIEW', 'VERIFIED', 'REJECTED', 'CONFLICTED', 'EXPIRED'}
KINDS = {'authority', 'road', 'segment', 'osm', 'match', 'boundary', 'tender', 'award',
         'contractor', 'project', 'contract', 'assignment', 'obligation'}
TRANSITIONS = {
    'DETECTED': {'VALIDATED', 'REJECTED'}, 'VALIDATED': {'ATTRIBUTED', 'REJECTED'},
    'ATTRIBUTED': {'GENERATED', 'REJECTED'}, 'GENERATED': {'PENDING_APPROVAL'},
    'PENDING_APPROVAL': {'SUBMITTED', 'REJECTED'}, 'SUBMITTED': {'ACKNOWLEDGED', 'REJECTED'},
    'ACKNOWLEDGED': {'UNDER_REVIEW', 'REJECTED'}, 'UNDER_REVIEW': {'ACTION_TAKEN', 'REJECTED'},
    'ACTION_TAKEN': {'RESOLVED', 'REOPENED'}, 'RESOLVED': {'REOPENED'},
    'REOPENED': {'UNDER_REVIEW'}, 'REJECTED': set(),
}


def now():
    return datetime.now(timezone.utc).isoformat()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def coordinate(point):
    lon, lat = point
    if not math.isfinite(lon) or not math.isfinite(lat) or not -180 <= lon <= 180 or not -90 <= lat <= 90:
        raise ValueError('Invalid longitude or latitude')
    return lon, lat


def lines(geometry):
    if not geometry:
        return []
    if isinstance(geometry, dict):
        if geometry['type'] not in {'LineString', 'MultiLineString'}:
            raise ValueError('Expected line geometry')
        geometry = geometry['coordinates']
    result = [geometry] if isinstance(geometry[0][0], (int, float)) else geometry
    for line in result:
        if len(line) < 2:
            raise ValueError('A line requires at least two coordinates')
        for point in line:
            coordinate(point)
    return result


def distance(point, geometry):
    lon, lat = coordinate(point)
    xscale = 111320 * math.cos(math.radians(lat))
    yscale = 110574
    best = math.inf
    for line in lines(geometry):
        for a, b in zip(line, line[1:]):
            ax, ay = (a[0] - lon) * xscale, (a[1] - lat) * yscale
            bx, by = (b[0] - lon) * xscale, (b[1] - lat) * yscale
            dx, dy = bx - ax, by - ay
            length = dx * dx + dy * dy
            t = max(0, min(1, -(ax * dx + ay * dy) / length)) if length else 0
            best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


class Registry:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY, organization TEXT NOT NULL, url TEXT NOT NULL,
            filename TEXT NOT NULL, sha256 TEXT NOT NULL, content BLOB NOT NULL,
            retrieved TEXT NOT NULL, publication TEXT);
        CREATE TABLE IF NOT EXISTS records (
            rowid INTEGER PRIMARY KEY, kind TEXT NOT NULL, id TEXT NOT NULL,
            payload TEXT NOT NULL, source_id TEXT REFERENCES documents(id),
            status TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE(kind,id));
        CREATE INDEX IF NOT EXISTS records_kind_status ON records(kind,status);
        CREATE INDEX IF NOT EXISTS match_segment_idx ON records(json_extract(payload,'$.segment_id')) WHERE kind='match';
        CREATE INDEX IF NOT EXISTS match_road_idx ON records(json_extract(payload,'$.road_id')) WHERE kind='match';
        CREATE INDEX IF NOT EXISTS segment_road_idx ON records(json_extract(payload,'$.road_id')) WHERE kind='segment';
        CREATE INDEX IF NOT EXISTS assignment_segment_idx ON records(json_extract(payload,'$.segment_id')) WHERE kind='assignment';

        CREATE TABLE IF NOT EXISTS revisions (
            version INTEGER PRIMARY KEY, kind TEXT NOT NULL, id TEXT NOT NULL,
            payload TEXT NOT NULL, source_id TEXT, status TEXT NOT NULL, updated TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS revisions_record ON revisions(kind,id);
        CREATE VIRTUAL TABLE IF NOT EXISTS spatial USING rtree(rowid,minx,maxx,miny,maxy);
        CREATE TABLE IF NOT EXISTS assessments (
            issue_id TEXT PRIMARY KEY, defect TEXT NOT NULL, result TEXT NOT NULL, updated TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS assessment_reviews (
            id INTEGER PRIMARY KEY, issue_id TEXT NOT NULL, defect_hash TEXT NOT NULL,
            segment_id TEXT NOT NULL, source_id TEXT NOT NULL REFERENCES documents(id),
            note TEXT NOT NULL, reviewed TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS assessment_reviews_issue ON assessment_reviews(issue_id,defect_hash,id);
        CREATE TABLE IF NOT EXISTS complaints (
            id TEXT PRIMARY KEY, issue_id TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS complaint_events (
            id INTEGER PRIMARY KEY, complaint_id TEXT REFERENCES complaints(id),
            status TEXT NOT NULL, timestamp TEXT NOT NULL, note TEXT);
        """)
        self.conn.commit()

    def close(self):
        self.conn.close()

    def add_document(self, path, organization, url, publication=None):
        path = Path(path)
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        identity = hashlib.sha256(canonical([organization, url, digest]).encode()).hexdigest()
        with self.conn:
            self.conn.execute('INSERT OR IGNORE INTO documents VALUES (?,?,?,?,?,?,?,?)',
                              (identity, organization, url, path.name, digest, data, now(), publication))
        return identity

    def document(self, source_id):
        row = self.conn.execute('SELECT * FROM documents WHERE id=?', (source_id,)).fetchone()
        return dict(row) if row else None

    def document_metadata(self, source_id):
        row = self.conn.execute('SELECT id,organization,url,filename,sha256,retrieved,publication FROM documents WHERE id=?', (source_id,)).fetchone()
        return dict(row) if row else None

    def has_document(self, source_id):
        return self.conn.execute('SELECT 1 FROM documents WHERE id=?', (source_id,)).fetchone() is not None

    def put(self, kind, identity, payload, source_id=None, status='UNVERIFIED'):
        self.put_many([(kind, identity, payload, source_id, status)])

    def put_many(self, records, preserve_reviewed_matches=False):
        with self.conn:
            self.conn.execute('BEGIN IMMEDIATE')
            for record in records:
                if preserve_reviewed_matches and record[0] == 'match':
                    prior = self.get('match', record[1])
                    if prior and prior['status'] not in {'PENDING_REVIEW', 'UNVERIFIED', 'EXTRACTED'}:
                        continue
                self._put_record(*record)

    def _put_record(self, kind, identity, payload, source_id=None, status='UNVERIFIED'):
        if kind not in KINDS or status not in STATUSES or not identity or not isinstance(payload, dict):
            raise ValueError('Invalid record kind, identity, payload, or status')
        if status == 'VERIFIED' and not self.has_document(source_id):
            raise ValueError('Verification requires a preserved source document')
        geometry = lines(payload.get('geometry')) if kind in {'segment', 'osm', 'project', 'assignment'} else []
        serialized = canonical(payload)
        timestamp = now()
        old = self.conn.execute('SELECT * FROM records WHERE kind=? AND id=?', (kind, identity)).fetchone()
        if old and old['source_id'] == source_id and status == 'EXTRACTED' and old['status'] in {'VERIFIED', 'REJECTED', 'CONFLICTED'}:
            prior = json.loads(old['payload'])
            if all(prior.get(key) == value for key, value in payload.items()):
                return
        newer_osm_version = False
        if old and kind == 'osm' and old['source_id'] != source_id:
            prior_version = str(json.loads(old['payload']).get('osm_version', ''))
            current_version = str(payload.get('osm_version', ''))
            if prior_version.isdigit() and current_version.isdigit():
                if int(current_version) < int(prior_version):
                    return
                newer_osm_version = int(current_version) > int(prior_version)
        if old and old['source_id'] != source_id and old['payload'] != serialized and not newer_osm_version and status in {'UNVERIFIED', 'EXTRACTED', 'PENDING_REVIEW'}:
            status = 'CONFLICTED'
        if old and (old['payload'], old['source_id'], old['status']) == (serialized, source_id, status):
            return
        self.conn.execute("""
            INSERT INTO records(kind,id,payload,source_id,status,updated) VALUES (?,?,?,?,?,?)
            ON CONFLICT(kind,id) DO UPDATE SET payload=excluded.payload,source_id=excluded.source_id,
            status=excluded.status,updated=excluded.updated
            """, (kind, identity, serialized, source_id, status, timestamp))
        self.conn.execute('INSERT INTO revisions(kind,id,payload,source_id,status,updated) VALUES (?,?,?,?,?,?)',
                          (kind, identity, serialized, source_id, status, timestamp))
        rowid = self.conn.execute('SELECT rowid FROM records WHERE kind=? AND id=?', (kind, identity)).fetchone()[0]
        self.conn.execute('DELETE FROM spatial WHERE rowid=?', (rowid,))
        if geometry:
            points = [point for line in geometry for point in line]
            xs, ys = zip(*points)
            self.conn.execute('INSERT INTO spatial VALUES (?,?,?,?,?)', (rowid, min(xs), max(xs), min(ys), max(ys)))

    @staticmethod
    def decode(row):
        return dict(row) | {'payload': json.loads(row['payload'])}

    def get(self, kind, identity):
        row = self.conn.execute('SELECT * FROM records WHERE kind=? AND id=?', (kind, identity)).fetchone()
        return self.decode(row) if row else None

    def search(self, kind=None, query='', limit=None, offset=0):
        if offset < 0 or (limit is not None and limit <= 0):
            raise ValueError('Invalid search pagination')
        return [self.decode(row) for row in self.conn.execute(
            'SELECT * FROM records WHERE (? IS NULL OR kind=?) AND (id LIKE ? OR payload LIKE ?) ORDER BY kind,id LIMIT ? OFFSET ?',
            (kind, kind, '%' + query + '%', '%' + query + '%', limit if limit is not None else -1, offset))]

    def history(self, kind, identity):
        return [self.decode(row) for row in self.conn.execute(
            'SELECT * FROM revisions WHERE kind=? AND id=? ORDER BY version', (kind, identity))]

    def candidates(self, point, radius=25, kind='segment'):
        x, y = coordinate(point)
        dx = radius / max(1, 111320 * math.cos(math.radians(y)))
        dy = radius / 110574
        rows = self.conn.execute("""
            SELECT records.* FROM spatial CROSS JOIN records ON records.rowid=spatial.rowid
            WHERE kind=? AND minx<=? AND maxx>=? AND miny<=? AND maxy>=?
            AND status NOT IN ('REJECTED','EXPIRED')
        """, (kind, x+dx, x-dx, y+dy, y-dy))
        result = []
        for raw in rows:
            row = self.decode(raw)
            meters = distance(point, row['payload']['geometry'])
            if meters <= radius:
                result.append(row | {'distance_m': round(meters, 3)})
        return sorted(result, key=lambda row: (row['distance_m'], row['id']))

    def verified(self, kind, identity):
        row = self.get(kind, identity)
        return row if row and row['status'] == 'VERIFIED' and self.has_document(row['source_id']) else None

    def assess(self, defect, persist=True):
        for key in ('issue_id', 'video_id', 'defect_category', 'detection_timestamp', 'detection_confidence', 'longitude', 'latitude'):
            if key not in defect or defect[key] is None:
                raise ValueError(f'Missing defect field: {key}')
        timestamp = datetime.fromisoformat(defect['detection_timestamp'].replace('Z', '+00:00'))
        if timestamp.tzinfo is None or not 0 <= defect['detection_confidence'] <= 1:
            raise ValueError('Timestamp must include timezone and confidence must be between zero and one')
        point = coordinate((defect['longitude'], defect['latitude']))
        accuracy = defect.get('gps_accuracy') or 0
        if not math.isfinite(accuracy) or accuracy < 0:
            raise ValueError('Invalid GPS accuracy')
        radius = max(15, accuracy)
        candidates = self.candidates(point, radius)
        defect_hash = hashlib.sha256(canonical(defect).encode()).hexdigest()
        prior_review = self.conn.execute('SELECT * FROM assessment_reviews WHERE issue_id=? AND defect_hash=? ORDER BY id DESC LIMIT 1',
                                         (defect['issue_id'],defect_hash)).fetchone()
        selected = next((row for row in candidates if prior_review and row['id']==prior_review['segment_id']
                         and row['status']=='VERIFIED' and self.has_document(prior_review['source_id'])),None)
        result = {'outcome': 'UNKNOWN', 'road_id': None, 'segment_id': None, 'authority_id': None,
                  'contractor_id': None, 'maintenance_status': 'UNKNOWN', 'source_ids': [],
                  'candidates': candidates, 'matching_confidence': None, 'unresolved': []}
        if not candidates:
            osm_candidates = self.candidates(point, radius, 'osm')
            if osm_candidates:
                result.update(outcome='REQUIRES_MANUAL_REVIEW', osm_candidates=osm_candidates)
                result['unresolved'].append('OSM geometry requires a verified official road cross-reference')
                result['source_ids'].extend(row['source_id'] for row in osm_candidates if row['source_id'])
            else:
                result['unresolved'].append('No known road segment at the reported location')
        elif len(candidates) > 1 and not selected and not (0 < accuracy <= 5 and candidates[0]['distance_m'] <= accuracy
                 and candidates[1]['distance_m'] - candidates[0]['distance_m'] > 2 * accuracy + 2):
            result['outcome'] = 'MULTIPLE_CANDIDATES'
            result['unresolved'].append('Multiple road segments within GPS search radius')
            road_ids = {row['payload'].get('road_id') for row in candidates}
            from .osm import names_compatible, alignment_at
            osm_candidates = [osm for osm in self.candidates(point,min(radius,max(5,accuracy)),'osm')
                              if osm['payload'].get('name')]
            supported = []
            for candidate in candidates:
                road = self.verified('road',candidate['payload'].get('road_id'))
                if not road:
                    continue
                if any(names_compatible(road['payload'].get('name'), osm['payload']['name']) and
                       alignment_at(point,candidate['payload']['geometry'],osm['payload']['geometry'])>=.8
                       for osm in osm_candidates):
                    supported.append(candidate)
            supported_roads = {candidate['payload']['road_id'] for candidate in supported}
            if len(supported_roads)==1:
                result['probable_road_id']=next(iter(supported_roads))
                result['probable_segment_ids']=[candidate['id'] for candidate in supported]
                result['osm_candidates']=osm_candidates
                result['source_ids'].extend(osm['source_id'] for osm in osm_candidates if osm['source_id'])
            authority_ids = {row['payload'].get('maintenance_authority_id') for row in candidates}
            if len(road_ids) == 1 and all(row['status']=='VERIFIED' for row in candidates):
                road = self.verified('road', next(iter(road_ids)))
                if road:
                    result['road_id'] = road['id']
                    result['source_ids'].extend([road['source_id'], *[row['source_id'] for row in candidates]])
                    if len(authority_ids) == 1:
                        authority = self.verified('authority', next(iter(authority_ids)))
                        if authority:
                            result['authority_id'] = authority['id']
                            result['source_ids'].append(authority['source_id'])
                            for row in candidates:
                                result['source_ids'].extend(row['payload'].get('authority_source_ids', []))
        else:
            segment = selected or candidates[0]
            road = self.verified('road', segment['payload'].get('road_id'))
            authority = self.verified('authority', segment['payload'].get('maintenance_authority_id'))
            result.update(segment_id=segment['id'], road_id=segment['payload'].get('road_id'),
                          matching_confidence=round(max(0, 1 - segment['distance_m'] / radius), 3))
            if segment['source_id']:
                result['source_ids'].append(segment['source_id'])
            if road:
                result['source_ids'].append(road['source_id'])
            result['candidate_authority_id'] = segment['payload'].get('candidate_maintenance_authority_id')
            candidate_projects = self.conn.execute(
                "SELECT * FROM records WHERE kind='match' AND json_extract(payload,'$.match_type')='PROJECT_ROAD' "
                "AND json_extract(payload,'$.road_id')=? AND status NOT IN ('REJECTED','EXPIRED')",
                (result['road_id'],)).fetchall()
            result['project_candidates'] = [self.decode(row) for row in candidate_projects]
            if result['project_candidates']:
                result['unresolved'].append('Project road-name association requires verification of work limits')
            from .osm import names_compatible, alignment_at
            named_osm = []
            if road:
                official_name = road['payload'].get('name')
                for osm in self.candidates(point, min(radius,max(5,accuracy)), 'osm'):
                    osm_name = osm['payload'].get('name')
                    if osm_name and official_name and alignment_at(point,segment['payload']['geometry'],osm['payload']['geometry']) >= .8:
                        match = self.verified('match',f"{segment['id']}:{osm['id']}")
                        names = [official_name,*road['payload'].get('alternative_names',[])]
                        compatible = bool(match) or any(names_compatible(name,osm_name) for name in names)
                        named_osm.append((osm,compatible))
            name_conflict = bool(named_osm) and not any(compatible for _,compatible in named_osm)
            if selected:
                result['manual_review'] = dict(prior_review)
                result['source_ids'].append(prior_review['source_id'])
            if name_conflict and not selected:
                result.update(outcome='REQUIRES_MANUAL_REVIEW',road_id=None,segment_id=None)
                result['unresolved'].append('Nearby aligned OSM road name conflicts with official road identity')
                result['osm_candidates'] = [osm for osm,_ in named_osm]
                result['source_ids'].extend(osm['source_id'] for osm,_ in named_osm if osm['source_id'])
            elif segment['status'] != 'VERIFIED' or not road or not authority:
                result['outcome'] = 'REQUIRES_MANUAL_REVIEW'
                result['unresolved'].append('Road geometry, road identity, or maintenance authority requires verification')
            else:
                result.update(outcome='AUTHORITY_ONLY', authority_id=authority['id'],
                              source_ids=[*result['source_ids'], segment['source_id'], road['source_id'], authority['source_id'],
                                          *segment['payload'].get('authority_source_ids', [])])
                self.attribute(result, defect, point, timestamp.date(), radius)
        result['source_ids'] = sorted(set(result['source_ids']))
        if persist:
            with self.conn:
                self.conn.execute('INSERT INTO assessments VALUES (?,?,?,?) ON CONFLICT(issue_id) DO UPDATE SET defect=excluded.defect,result=excluded.result,updated=excluded.updated',
                                  (defect['issue_id'], canonical(defect), canonical(result), now()))
        return result

    def assessment(self, issue_id):
        row = self.conn.execute('SELECT * FROM assessments WHERE issue_id=?',(issue_id,)).fetchone()
        if not row:
            raise ValueError('Assessment not found')
        return {'issue_id':issue_id,'defect':json.loads(row['defect']),'result':json.loads(row['result']),'updated':row['updated'],
                'reviews':[dict(value) for value in self.conn.execute('SELECT * FROM assessment_reviews WHERE issue_id=? ORDER BY id',(issue_id,))]}

    def review_assessment(self, issue_id, segment_id, source_id, note):
        if not self.has_document(source_id) or not note.strip():
            raise ValueError('Manual selection requires preserved evidence and reviewer notes')
        previous=self.assessment(issue_id)
        defect=previous['defect']
        current=self.assess(defect,persist=False)
        if not any(row['id']==segment_id and row['status']=='VERIFIED' for row in current['candidates']):
            raise ValueError('Selected segment is not a verified candidate at the reported GPS location')
        digest=hashlib.sha256(canonical(defect).encode()).hexdigest()
        with self.conn:
            self.conn.execute('INSERT INTO assessment_reviews(issue_id,defect_hash,segment_id,source_id,note,reviewed) VALUES (?,?,?,?,?,?)',
                              (issue_id,digest,segment_id,source_id,note,now()))
        return self.assess(defect)

    def attribute(self, result, defect, point, detected, radius):
        possible = []
        confirmed = []
        potential_relationships = []
        for row in self.search('assignment'):
            data = row['payload']
            if row['status'] in {'REJECTED', 'EXPIRED'}:
                continue
            if data.get('segment_id') != result['segment_id'] or data.get('role') not in {'AWARDED', 'EXECUTING'}:
                continue
            project = self.verified('project', data.get('project_id'))
            contract = self.verified('contract', data.get('contract_id'))
            contractor = self.verified('contractor', data.get('contractor_id'))
            if not project or not contract or not contractor or project['id'] not in contract['payload'].get('project_ids', [contract['payload'].get('project_id')]):
                continue
            if result['segment_id'] not in project['payload'].get('segment_ids', []):
                continue
            geometry = data.get('geometry') or project['payload'].get('geometry')
            if not geometry or distance(point, geometry) > min(radius, 10):
                continue
            if data.get('authority_id') != result['authority_id']:
                continue
            possible.append(row['id'])
            award = self.verified('award', data.get('award_id'))
            award_payload = award['payload'] if award else {}
            award_proven = bool(award and award_payload.get('role') in {'AWARDED','EXECUTING'} and
                award_payload.get('contract_id') == contract['id'] and award_payload.get('contractor_id') == contractor['id'] and
                project['id'] in award_payload.get('project_ids', [award_payload.get('project_id')]))
            relationship = {'assignment_id':row['id'],'project_id':project['id'],'contract_id':contract['id'],
                            'contractor_id':contractor['id'],'contractor_name':contractor['payload']['name'],
                            'award_verified':award_proven,'maintenance_status':'UNKNOWN'}
            potential_relationships.append(relationship)
            result['source_ids'].extend(source_id for source_id in
                [row['source_id'],project['source_id'],contract['source_id'],contractor['source_id'],
                 award['source_id'] if award else None] if source_id)
            if not award_proven or not self.has_document(data.get('award_source_id')) or row['status'] != 'VERIFIED':
                continue
            for obligation in data.get('obligations', []):
                if obligation.get('document_type') in {'DRAFT','BID_TEMPLATE','GUIDELINE'}:
                    continue
                if obligation.get('verification_status','VERIFIED') != 'VERIFIED':
                    continue
                if not obligation.get('source_id') or not self.has_document(obligation['source_id']):
                    continue
                if defect['defect_category'] not in obligation.get('defect_categories', []):
                    continue
                try:
                    start = date.fromisoformat(obligation['start'])
                    end = date.fromisoformat(obligation['end'])
                except (KeyError, TypeError, ValueError):
                    continue
                if start <= detected <= end:
                    relationship['maintenance_status'] = 'ACTIVE'
                    confirmed.append((row, project, contract, contractor, obligation))
                    break
        if potential_relationships:
            result['potential_relationships'] = potential_relationships
        if len(confirmed) == 1 and len(possible) == 1:
            row, project, contract, contractor, obligation = confirmed[0]
            result.update(outcome='VERIFIED_CONTRACTOR', contractor_id=contractor['id'], project_id=project['id'],
                          contract_id=contract['id'], maintenance_status='ACTIVE', obligation=obligation)
            result['source_ids'].extend([row['source_id'], project['source_id'], contract['source_id'],
                                        contractor['source_id'], row['payload']['award_source_id'], obligation['source_id'],
                                        *obligation.get('supporting_source_ids', [])])
        elif len(possible) > 1:
            result.update(outcome='MULTIPLE_CANDIDATES', assignment_candidates=possible)
        elif possible:
            result.update(outcome='POTENTIAL_CONTRACTOR', assignment_candidates=possible)
        if result['outcome'] != 'VERIFIED_CONTRACTOR':
            result['unresolved'].append('Applicable contractor responsibility has not been established')

    def generate_complaint(self, defect):
        assessment = self.assess(defect)
        authority = self.verified('authority', assessment['authority_id'])
        road = self.verified('road', assessment['road_id'])
        if not authority:
            raise ValueError('A verified complaint recipient is required')
        text = (f"To: {authority['payload']['name']}\n"
                f"Road: {road['payload']['name']}\n"
                f"Coordinates: {defect['latitude']}, {defect['longitude']}\n"
                f"Observed: {defect['detection_timestamp']}\n"
                f"Defect: {defect['defect_category']}\n"
                f"Video reference: {defect.get('video_reference') or defect['video_id']}\n"
                "Please inspect the reported defect, arrange appropriate corrective work, and provide a response.\n")
        if assessment['outcome'] == 'VERIFIED_CONTRACTOR':
            contractor = self.get('contractor', assessment['contractor_id'])
            text += f"Documented contractor: {contractor['payload']['name']}\nContract: {assessment['contract_id']}\n"
            obligation = assessment['obligation']
            project = self.get('project', assessment['project_id'])
            if project:
                text += f"Relevant project: {project['payload'].get('name')}\n"
            description = obligation.get('description') or obligation.get('type')
            text += f"Applicable documented obligation: {description}\n"
            text += f"Effective period: {obligation.get('start')} to {obligation.get('end')}\n"
            text += "Please verify the defect on site and coordinate the required repair under the documented maintenance arrangement.\n"
        text += 'Supporting source references:\n'
        for identity in assessment['source_ids']:
            source = self.document_metadata(identity)
            if source:
                text += f"{source['organization']} | {source['filename']} | {source['url']} | SHA-256 {source['sha256']}\n"

        identity = str(uuid.uuid4())
        payload = {'id': identity, 'text': text, 'assessment': assessment, 'defect': defect}
        with self.conn:
            self.conn.execute('INSERT INTO complaints VALUES (?,?,?,?)',
                              (identity, defect['issue_id'], canonical(payload), 'PENDING_APPROVAL'))
            for status in ('DETECTED', 'VALIDATED', 'ATTRIBUTED', 'GENERATED', 'PENDING_APPROVAL'):
                self.conn.execute('INSERT INTO complaint_events(complaint_id,status,timestamp,note) VALUES (?,?,?,?)',
                                  (identity, status, now(), 'Generated locally'))
        return payload | {'status': 'PENDING_APPROVAL'}

    def complaint(self, identity):
        row = self.conn.execute('SELECT * FROM complaints WHERE id=?', (identity,)).fetchone()
        if not row:
            raise ValueError('Complaint not found')
        return json.loads(row['payload']) | {'status': row['status'], 'events': [
            dict(event) for event in self.conn.execute('SELECT * FROM complaint_events WHERE complaint_id=? ORDER BY id', (identity,))]}

    def transition(self, identity, status, note='', authorized=False):
        with self.conn:
            self.conn.execute('BEGIN IMMEDIATE')
            current = self.complaint(identity)
            if status not in TRANSITIONS[current['status']]:
                raise ValueError('Invalid complaint transition')
            if status == 'SUBMITTED' and (not authorized or not note.strip()):
                raise ValueError('Submission requires authorization and receipt details')
            if status == 'RESOLVED' and not note.strip():
                raise ValueError('Resolution requires inspection evidence')
            self.conn.execute('UPDATE complaints SET status=? WHERE id=?', (status, identity))
            self.conn.execute('INSERT INTO complaint_events(complaint_id,status,timestamp,note) VALUES (?,?,?,?)',
                              (identity, status, now(), note))
        return self.complaint(identity)

    def inspect_complaint(self, identity, inspection_file, evidence_file):
        """Record a repeat inspection and preserve both its report and original evidence."""
        inspection_file = Path(inspection_file)
        inspection = json.loads(inspection_file.read_text())
        current = self.complaint(identity)
        if not isinstance(inspection.get('inspector'), str) or not inspection['inspector'].strip() or inspection.get('result') not in {'REPAIRED', 'NOT_REPAIRED'}:
            raise ValueError('Inspection requires inspector and REPAIRED or NOT_REPAIRED result')
        observed = datetime.fromisoformat(inspection['observed_at'].replace('Z', '+00:00'))
        initial = datetime.fromisoformat(current['defect']['detection_timestamp'].replace('Z', '+00:00'))
        if observed.tzinfo is None or observed <= initial or observed > datetime.now(timezone.utc):
            raise ValueError('Inspection must have a valid later, nonfuture timestamp')
        point = coordinate((inspection['longitude'], inspection['latitude']))
        defect = current['defect']
        if distance(point, [[defect['longitude'], defect['latitude']], [defect['longitude'], defect['latitude']]]) > 25:
            raise ValueError('Inspection location is more than 25 metres from the defect')
        status = 'RESOLVED' if inspection['result'] == 'REPAIRED' else 'REOPENED'
        if status not in TRANSITIONS[current['status']]:
            raise ValueError('Inspection does not match the current complaint workflow state')
        # Preserve the operator's evidence without assuming that photo content proves repair.
        report_id = self.add_document(inspection_file, 'Field inspection operator', f'urn:roadscan:inspection:{identity}')
        evidence_id = self.add_document(evidence_file, 'Field inspection operator', f'urn:roadscan:inspection-evidence:{identity}')
        return self.transition(identity, status, canonical({'inspection': inspection, 'report_source_id': report_id,
                               'evidence_source_id': evidence_id}))

    def coverage(self):
        return [dict(row) for row in self.conn.execute(
            'SELECT kind,status,count(*) AS count FROM records GROUP BY kind,status ORDER BY kind,status')]

    def backup(self, destination):
        with sqlite3.connect(destination) as target:
            self.conn.backup(target)
