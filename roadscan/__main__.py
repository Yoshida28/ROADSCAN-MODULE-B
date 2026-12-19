"""Command line entry point for local ROADSCAN operations."""
import argparse
import json
import sys
from pathlib import Path

from .core import Registry, KINDS, STATUSES
from .ingest import import_geojson, import_records, import_gcc_bus_roads, import_osm_xml, import_gcc_projects, import_gcc_project_detail, import_gcc_contractor_history, match_road_names, match_osm, quality_issues, evaluate
from .output import complaint_pdf


def load(path):
    return json.loads(Path(path).read_text())


def main():
    parser = argparse.ArgumentParser(prog='roadscan', description='Local road responsibility registry')
    parser.add_argument('--db', default='data/roadscan.sqlite3')
    commands = parser.add_subparsers(dest='operation', required=True)
    for command in ('import-records', 'import-geojson', 'import-gcc-bus-roads', 'import-osm-xml', 'import-gcc-projects', 'import-gcc-project-detail', 'import-gcc-contractor-history', 'add-document'):
        sub = commands.add_parser(command)
        sub.add_argument('file')
        sub.add_argument('--url', required=True)
        if command not in {'import-gcc-bus-roads', 'import-osm-xml', 'import-gcc-projects', 'import-gcc-project-detail', 'import-gcc-contractor-history'}:
            sub.add_argument('--organization', required=True)
        if command == 'import-gcc-projects':
            sub.add_argument('--financial-year', required=True)
        if command == 'import-geojson':
            sub.add_argument('--kind', choices=['segment', 'osm', 'boundary'], required=True)
    sub = commands.add_parser('search')
    sub.add_argument('--kind', choices=sorted(KINDS))
    sub.add_argument('--query', default='')
    sub.add_argument('--limit', type=int)
    sub.add_argument('--offset', type=int, default=0)
    sub = commands.add_parser('review')
    sub.add_argument('kind', choices=sorted(KINDS))
    sub.add_argument('id')
    sub.add_argument('status', choices=sorted(STATUSES))
    sub.add_argument('--note', required=True)
    sub.add_argument('--source')
    sub = commands.add_parser('put')
    sub.add_argument('kind', choices=sorted(KINDS))
    sub.add_argument('id')
    sub.add_argument('file')
    sub.add_argument('--source')
    sub = commands.add_parser('match-osm')
    sub.add_argument('id')
    sub = commands.add_parser('history')
    sub.add_argument('kind')
    sub.add_argument('id')
    sub = commands.add_parser('document')
    sub.add_argument('id')
    sub.add_argument('--output')
    for command in ('assess', 'complain', 'evaluate'):
        sub = commands.add_parser(command)
        sub.add_argument('file')
        if command == 'complain':
            sub.add_argument('--pdf')
    sub=commands.add_parser('assessment')
    sub.add_argument('id')
    sub=commands.add_parser('review-assessment')
    sub.add_argument('id')
    sub.add_argument('segment_id')
    sub.add_argument('--source',required=True)
    sub.add_argument('--note',required=True)
    sub = commands.add_parser('complaint')
    sub.add_argument('id')
    sub = commands.add_parser('transition')
    sub.add_argument('id')
    sub.add_argument('status')
    sub.add_argument('--note', required=True)
    sub.add_argument('--authorized', action='store_true')
    sub = commands.add_parser('inspect-complaint')
    sub.add_argument('id')
    sub.add_argument('inspection')
    sub.add_argument('evidence')
    sub = commands.add_parser('backup')
    sub.add_argument('destination')
    sub = commands.add_parser('serve')
    sub.add_argument('--port', type=int, default=8765)
    commands.add_parser('coverage')
    sub = commands.add_parser('pilot-report')
    sub.add_argument('--controls', default='data/validation/contract-controls.json')
    sub.add_argument('--road-controls', default='data/validation/road-controls.json')
    commands.add_parser('match-road-names')
    sub = commands.add_parser('import-gcc-gis')
    sub.add_argument('directory')
    commands.add_parser('match-project-roads')
    sub=commands.add_parser('import-indexed-award-observations')
    sub.add_argument('manifest')
    sub.add_argument('directory')
    sub=commands.add_parser('collect-gcc-project-details')
    sub.add_argument('directory')
    sub.add_argument('--workers', type=int, default=4)
    sub.add_argument('--limit', type=int)
    sub=commands.add_parser('collect-gcc-contractor-histories')
    sub.add_argument('directory')
    sub.add_argument('manifest')
    sub.add_argument('--workers', type=int, default=4)
    sub=commands.add_parser('corroborate-state-highways')
    sub.add_argument('file')
    commands.add_parser('extend-bypass-scope')
    sub=commands.add_parser('verify-itel-corridor')
    sub.add_argument('file')
    sub=commands.add_parser('verify-municipal-vesting')
    sub.add_argument('file')
    sub=commands.add_parser('verify-gcc-jurisdiction')
    sub.add_argument('file')
    sub.add_argument('--url',required=True)
    sub=commands.add_parser('import-pilot-contract-evidence')
    sub.add_argument('directory')
    sub = commands.add_parser('import-gcc-council-awards')
    sub.add_argument('file')
    sub.add_argument('--url', required=True)
    sub = commands.add_parser('match-osm-citywide')
    sub.add_argument('--radius', type=float, default=20)
    sub.add_argument('--limit', type=int)
    sub.add_argument('--workers', type=int, default=1, help='Parallel matching processes (default: 1)')
    sub = commands.add_parser('import-osm-extract')
    sub.add_argument('file')
    sub.add_argument('--url', required=True)
    sub.add_argument('--bounds', nargs=4, type=float)
    commands.add_parser('quality')
    args = parser.parse_args()
    if args.operation == 'serve':
        from .api import create_app
        create_app(args.db).run(host='127.0.0.1', port=args.port)
        return 0
    db = Registry(args.db)
    try:
        op = args.operation
        if op == 'import-records':
            result = {'imported': import_records(db, args.file, args.organization, args.url)}
        elif op == 'import-geojson':
            result = {'imported': import_geojson(db, args.file, args.organization, args.url, args.kind)}
        elif op == 'import-gcc-bus-roads':
            result = {'imported': import_gcc_bus_roads(db, args.file, args.url)}
        elif op == 'import-osm-xml':
            result = import_osm_xml(db, args.file, args.url)
        elif op == 'import-gcc-projects':
            result = {'imported': import_gcc_projects(db, args.file, args.url, args.financial_year)}
        elif op == 'import-gcc-project-detail':
            result = {'project_id': import_gcc_project_detail(db, args.file, args.url)}
        elif op == 'import-gcc-contractor-history':
            result = {'imported': import_gcc_contractor_history(db, args.file, args.url)}
        elif op == 'add-document':
            result = {'source_id': db.add_document(args.file, args.organization, args.url)}
        elif op == 'search':
            result = db.search(args.kind, args.query, args.limit, args.offset)
        elif op == 'review':
            row = db.get(args.kind, args.id)
            if not row:
                raise ValueError('Record not found')
            if not args.note.strip():
                raise ValueError('Provide reviewer notes')
            payload = row['payload'] | {'reviewer_notes': args.note}
            db.put(args.kind, args.id, payload, args.source or row['source_id'], args.status)
            result = db.get(args.kind, args.id)
        elif op == 'put':
            db.put(args.kind, args.id, load(args.file), args.source)
            result = db.get(args.kind, args.id)
        elif op == 'import-gcc-gis':
            from .gcc import import_snapshot
            result = import_snapshot(db, args.directory)
        elif op == 'match-osm-citywide':
            from .osm import match_citywide
            result = match_citywide(db, args.radius, args.limit, args.workers)
        elif op == 'import-osm-extract':
            from .osm import import_osm_extract, official_bounds
            result = import_osm_extract(db, args.file, args.url, args.bounds or official_bounds(db))
        elif op == 'import-gcc-council-awards':
            from .awards import import_council_pdf
            result = import_council_pdf(db, args.file, args.url)
        elif op == 'import-pilot-contract-evidence':
            from .pilot_evidence import import_raajmarg, import_race_course, import_nhai_reports, import_tnrdc_report, import_complete_streets_package2, import_bypass_major_award
            result = {'raajmarg':import_raajmarg(db,args.directory),'race_course':import_race_course(db,args.directory),
                      'nhai_reports':import_nhai_reports(db,args.directory),'tnrdc':import_tnrdc_report(db,args.directory)}
            if (Path(args.directory) / 'gcc-council-resolution-2024-10-29.pdf').is_file():
                result['complete_streets_package2'] = import_complete_streets_package2(db, args.directory)
            if all((Path(args.directory) / name).is_file() for name in ('nhai-bypass-major-award-2024.pdf', 'nhai-bypass-major-progress-2025.pdf')):
                result['bypass_major_award'] = import_bypass_major_award(db, args.directory)
        elif op == 'import-indexed-award-observations':
            from .awards import import_indexed_award_observations
            result = import_indexed_award_observations(db, args.manifest, args.directory)
        elif op == 'collect-gcc-project-details':
            from .gcc_public import collect_project_details
            result = collect_project_details(db, args.directory, args.workers, args.limit)
        elif op == 'collect-gcc-contractor-histories':
            from .gcc_public import collect_contractor_histories
            result = collect_contractor_histories(db, args.directory, load(args.manifest), args.workers)
        elif op == 'corroborate-state-highways':
            from .gcc import corroborate_state_highways
            result = corroborate_state_highways(db, args.file)
        elif op == 'extend-bypass-scope':
            from .pilot_evidence import extend_reviewed_bypass_scope
            result = extend_reviewed_bypass_scope(db)
        elif op == 'verify-itel-corridor':
            from .pilot_evidence import verify_itel_corridor
            result = verify_itel_corridor(db, args.file)
        elif op == 'verify-municipal-vesting':
            from .gcc import verify_municipal_vesting
            result = verify_municipal_vesting(db, args.file)
        elif op == 'verify-gcc-jurisdiction':
            from .gcc import verify_municipal_jurisdiction
            result = verify_municipal_jurisdiction(db,args.file,args.url)
        elif op == 'match-project-roads':
            from .gcc import match_project_roads
            result = {'new_candidates': match_project_roads(db)}
        elif op == 'match-road-names':
            result = {'name_candidates': match_road_names(db)}
        elif op == 'match-osm':
            result = match_osm(db, args.id)
        elif op == 'history':
            result = db.history(args.kind, args.id)
        elif op == 'document':
            result = db.document(args.id)
            if result is None:
                raise ValueError('Document not found')
            content = result.pop('content')
            if args.output:
                Path(args.output).write_bytes(content)
        elif op == 'assess':
            result = db.assess(load(args.file))
        elif op == 'complain':
            result = db.generate_complaint(load(args.file))
            if args.pdf:
                complaint_pdf(result, args.pdf)
        elif op == 'assessment':
            result = db.assessment(args.id)
        elif op == 'review-assessment':
            result = db.review_assessment(args.id,args.segment_id,args.source,args.note)
        elif op == 'complaint':
            result = db.complaint(args.id)
        elif op == 'inspect-complaint':
            result = db.inspect_complaint(args.id, args.inspection, args.evidence)
        elif op == 'transition':
            result = db.transition(args.id, args.status, args.note, args.authorized)
        elif op == 'evaluate':
            result = evaluate(load(args.file))
        elif op == 'pilot-report':
            from .pilot_report import pilot_report
            result = pilot_report(db, load(args.controls) if Path(args.controls).is_file() else None,
                                  load(args.road_controls) if Path(args.road_controls).is_file() else None)
        elif op == 'coverage':
            result = db.coverage()
        elif op == 'quality':
            result = quality_issues(db)
        elif op == 'backup':
            db.backup(args.destination)
            result = {'backup': args.destination}
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f'ROADSCAN: {error}', file=sys.stderr)
        return 1
    finally:
        db.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
