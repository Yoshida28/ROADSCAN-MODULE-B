"""Measured pilot coverage and reproducible documentary controls."""
from collections import Counter
from .ingest import evaluate


def pilot_report(db, controls=None, road_controls=None):
    segments = db.conn.execute("""SELECT count(*) AS total,
        sum(CASE WHEN json_extract(payload,'$.authority_status')='VERIFIED' THEN 1 ELSE 0 END) AS authority_verified
        FROM records WHERE kind='segment' AND status='VERIFIED'""").fetchone()
    match_counts = dict(db.conn.execute("""SELECT json_extract(payload,'$.outcome'),count(*) FROM records
        WHERE kind='match' AND json_extract(payload,'$.match_type')='OSM_SEARCH' GROUP BY 1"""))
    assignments = db.search('assignment')
    obligations = db.search('obligation')
    counts = {'verified_road_segments': segments['total'], 'verified_authority_segments': segments['authority_verified'] or 0,
              'ownership_evidence': dict(db.conn.execute("SELECT coalesce(json_extract(payload,'$.ownership_status'),json_extract(payload,'$.ownership_classification'),CASE WHEN json_extract(payload,'$.ownership_authority_id') IS NOT NULL THEN 'DOCUMENTED_AUTHORITY_SCOPE' ELSE 'UNKNOWN' END),count(*) FROM records WHERE kind='segment' AND status='VERIFIED' GROUP BY 1")),
              'osm_search_outcomes': match_counts, 'document_count': db.conn.execute('SELECT count(*) FROM documents').fetchone()[0],
              'award_roles': dict(Counter(r['payload'].get('role', 'UNKNOWN') for r in db.search('award') if r['status']=='VERIFIED')),
              'verified_assignments': sum(r['status']=='VERIFIED' for r in assignments),
              'verified_obligations': sum(r['status']=='VERIFIED' for r in obligations)}
    coverage_query = db.conn.execute("""WITH award_projects AS (
        SELECT json_extract(payload,'$.project_id') AS project_id FROM records WHERE kind='award' AND status='VERIFIED'
        UNION SELECT value FROM records,json_each(json_extract(payload,'$.project_ids')) WHERE kind='award' AND status='VERIFIED'
        ) SELECT count(DISTINCT json_extract(m.payload,'$.road_id')) FROM records m JOIN award_projects a
        ON json_extract(m.payload,'$.project_id')=a.project_id WHERE m.kind='match' AND m.status='PENDING_REVIEW'
        AND json_extract(m.payload,'$.match_type')='PROJECT_ROAD'""")
    counts['road_ids_with_verified_award_candidate_links'] = coverage_query.fetchone()[0]
    counts['projects_with_verified_publication_details'] = db.conn.execute("SELECT count(*) FROM records WHERE kind='project' AND json_extract(payload,'$.published_detail_status')='VERIFIED_PUBLICATION'").fetchone()[0]
    counts['contracts_with_documented_work_start'] = sum(bool(r['payload'].get('actual_start_date') or r['payload'].get('concession_start')) for r in db.search('contract') if r['status']=='VERIFIED')
    counts['contracts_with_actual_completion_date'] = sum(bool(r['payload'].get('actual_completion_date')) for r in db.search('contract') if r['status']=='VERIFIED')
    checks = {}
    for group, cases in (controls or {}).items():
        results = []
        for case in cases:
            if not case.get('source_url') or not case.get('review_notes'):
                raise ValueError('Every documentary control requires source URL and reviewer notes')
            if group == 'contractor_identity':
                award = db.verified('award', case['award_id'])
                party = db.verified('contractor', award['payload'].get('contractor_id')) if award else None
                predicted = party['payload'].get('name') if party else None
            elif group == 'project_road_association':
                project = db.verified('project', case['project_id'])
                predicted = case['segment_id'] if project and case['segment_id'] in project['payload'].get('segment_ids', []) else None
            elif group == 'contractor_attribution':
                assessment = db.assess(case['defect'], persist=False)
                predicted = assessment['contractor_id'] if assessment['outcome']=='VERIFIED_CONTRACTOR' else None
            else:
                raise ValueError(f'Unsupported control group: {group}')
            results.append(case | {'predicted': predicted})
        checks[group] = {'metrics': evaluate(results), 'results': results}
    if road_controls:
        verified = [row for row in road_controls['results'] if row.get('ground_truth_status') == 'VERIFIED_DOCUMENTARY']
        checks['road_matching'] = {'metrics': evaluate(verified), 'controls_reviewed': len(verified),
                                   'unresolved_source_discrepancies': len(road_controls['results']) - len(verified),
                                   'context': road_controls.get('metrics_context')}
    return {'coverage': counts, 'records': db.coverage(), 'documentary_controls': checks,
            'pilot_readiness': 'PENDING_INDEPENDENT_FIELD_AND_CONTRACT_VALIDATION',
            'limitations': ['Documentary controls use reviewed sources and synthetic GPS observations on stored geometry; they are not field inspections.',
                'Independent field road matching, contract scope, completion and maintenance clause validation remain required.',
                'Actual authorized grievance submission and follow-up repair inspection require an operator.']}
