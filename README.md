# ROADSCAN — Module B

ROADSCAN Module B is a local, evidence-backed registry for Chennai roads, public works, contractors, awards, and maintenance obligations. It accepts Module A defect assessments, matches GPS observations to official road geometry, and prepares reviewable complaint drafts. It is designed to distinguish a documented fact from a candidate match or an unknown.

## What is included

- Python CLI, SQLite registry with spatial indexing, and loopback Flask API.
- Importers for Greater Chennai Corporation (GCC) GIS, OSM extracts, GCC works and council award records, and selected NHAI/TNRDC contract evidence.
- Provenance and revision history for imported records, explicit review states, candidate road matching, complaint PDF generation, and database backup.
- Automated unit tests using synthetic fixtures. The local snapshot's road-control validation summary is in [`data/validation/road-controls.json`](data/validation/road-controls.json).

The working database and original source archive are deliberately not committed: together they are large (the local SQLite database is over 1 GB), include a regional OSM PBF, and contain copies of source documents. The validation JSON is a summary, not a substitute for those source records. Start with a new local database and supply the source files you are entitled to use.

## Setup

Python 3.11 or newer is recommended. From the repository root:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m roadscan --help
```

The default database path is `data/roadscan.sqlite3`; its parent directory is created as needed. Choose a separate database with the global `--db` option before the subcommand, for example `python -m roadscan --db /path/to/chennai.sqlite3 coverage`.

## Import data

The import commands preserve source identity and create records with an appropriate review state. Keep original files, publication URLs, dates, and licensing terms with the working dataset. The commands below assume you have downloaded the described files; no bulk government or OSM data is bundled in this Git repository.

### GCC roads and boundaries

Prepare a GCC GIS snapshot directory containing `manifest.json`, one or more `roads-*.geojson` feature collections, `wards.geojson`, and zone GeoJSON, following the published GCC FeatureServer layers and the manifest format used by the importer. Then run:

```sh
python -m roadscan import-gcc-gis /path/to/gcc-gis-snapshot
python -m roadscan coverage
```

Official layers:

- [GCC EDP 2025 road FeatureServer](https://gisgcc.chennaicorporation.gov.in/server/rest/services/GCCDepts/EDPMobile2025/FeatureServer/0)
- [GCC ward and zone boundary service](https://gisgcc.chennaicorporation.gov.in/server/rest/services/GCCDepts/GCC_COLLABORATION_LAYER/MapServer)
- [GCC Roads Department](https://chennaicorporation.gov.in/gcc/department/road/)

The importer checks the snapshot manifest counts and retains published IDs and fields. Importing a feature verifies the source record against that publication; it does not establish field accuracy or a contractor's liability.

### OpenStreetMap

Obtain an OSM PBF extract covering Chennai and the full GCC road extent from a source that permits your intended use. Record its exact URL, snapshot date, and [ODbL attribution](https://www.openstreetmap.org/copyright). Then import and match:

```sh
python -m roadscan import-osm-extract /path/to/chennai-region.osm.pbf --url 'SOURCE_URL'
python -m roadscan match-osm-citywide --workers 4
```

The importer bounds extracted ways to the official road inventory extent plus a small buffer. The optional `--workers` argument distributes disjoint road groups across processes; SQLite serializes batch writes. The matcher produces review candidates; a geometric or name match alone is not a verified road identity. OSM data is © OpenStreetMap contributors and is available under the ODbL.

### Works, awards, and contract evidence

Use `import-gcc-council-awards`, `import-pilot-contract-evidence`, `import-gcc-projects`, and `import-gcc-contractor-history` for the source formats those importers expect. See `python -m roadscan COMMAND --help` and the importer implementations for required filenames, pages, and expected source phrases. The relevant public sources include [GCC completed works](https://portal.chennaicorporation.gov.in/gcc/citizen-details/location-service/frm_works_completed.jsp), [GCC contractor history](https://erp.chennaicorporation.gov.in/pgr/citizen/ContractorListDet.jsp), [Tamil Nadu eProcurement](https://tntenders.gov.in/), [NHAI](https://nhai.gov.in/), and [TNRDC](https://tnrdc.com/).

Treat extracted project listings, tender bids, award records, signed agreements, completion certificates, defect-liability clauses, and active maintenance obligations as different evidence. ROADSCAN does not infer an award from lowest bid, a work area from a project title, or a current obligation from an expired or incomplete record. Conflicting or incomplete evidence must remain in review.

## Use the registry

```sh
python -m roadscan coverage
python -m roadscan search --kind road --query 'Sterling Road'
python -m roadscan search --kind contractor
python -m roadscan quality
python -m roadscan serve
```

### Interactive Chennai road map

After importing the local registry, run `python -m roadscan serve` and open [http://127.0.0.1:8765](http://127.0.0.1:8765). The map uses the actual stored road geometry and a dependency-free Canvas renderer. Search by road name, ID, ward or zone, pan and zoom, and click a segment to inspect its linked projects, tenders, awards, contractors, contracts, obligations, cross-references and original source documents. Verified authority, unverified authority, and selection are visually distinguished. Candidate links retain their review status. The map works offline and needs no map tile service. Switch to the on-demand OSM reference layer to inspect additional mapped ways, their tags and official-road cross-reference candidates.

The API listens only on `127.0.0.1:8765`. Submit Module A assessments to `POST http://127.0.0.1:8765/api/assessments`, or pass a saved JSON document to `python -m roadscan assess assessment.json`. An assessment should include an issue ID, defect category, timestamp, latitude/longitude, and GPS accuracy. Original and annotated evidence paths, video reference, and vehicle direction can be supplied when available.

Other useful commands:

```sh
python -m roadscan search --kind match
python -m roadscan document SOURCE_ID --output original-source.pdf
python -m roadscan history KIND ID
python -m roadscan review KIND ID VERIFIED --note 'Describe the evidence reviewed' --source SOURCE_ID
python -m roadscan complain assessment.json --pdf draft.pdf
python -m roadscan backup backup.sqlite3
```

Complaint output is a draft. Submission is operator-mediated; use the transition command only after an authorized operator has submitted it and has an external acknowledgement:

```sh
python -m roadscan transition COMPLAINT_ID SUBMITTED --authorized --note 'Acknowledgement/reference'
```

Contractor attribution requires a verified applicable award, road/project assignment, and active obligation whose source documents support the location, dates, and defect category. If any element is unknown, conflicted, or expired, the complaint workflow withholds the contractor attribution.

## Current local data snapshot and limits

The validation summary was produced from the local working database, which is not shipped here. Its counts describe that source snapshot and are not guaranteed to reproduce from a fresh clone without the same dated source files and review decisions.

At the time the local summary was prepared, it contained 37,054 verified GCC road IDs represented as 56,515 segments, and 87,839 extracted OSM ways from a regional PBF intersecting the GCC road extent. This is citywide extent coverage, not a claim that every road has a correct OSM counterpart; candidate matches still require review. GCC GIS geometry is publication-verified, not field-surveyed.

Official documents supported 131 award/contract records and 81 contractor records in that local snapshot. Twelve obligation records represent source-documented maintenance roles, but do not all establish a currently enforceable, defect-specific duty. The snapshot includes verified assignments for selected corridors and GCC work, while many road-to-project links remain pending. Contractor responsibility is not established citywide. Check current source documents and dates before operational use.


The latest four-process matching pass processed all 56,515 official segments: 26,513 had one candidate, 24,812 had multiple candidates, and 5,190 had none. These are search outcomes; the candidate links still require review. The October 2024 GCC council resolution 442/2024 additionally documents selection of Mars Construction for Complete Streets Package 2. The original Letter of Acceptance, signed agreement, operative maintenance clauses, and digitally reviewed route extent remain outstanding.

Before a field pilot, independently review road matching and location accuracy against ground truth; resolve high-priority pending project/road links; obtain executed awards, agreements, completion and handover evidence, amendments, and active maintenance/DLP clauses; confirm operative scope and contacts with the relevant authority; and test the operator complaint and acknowledgement workflow. The included unit tests test software behavior, not Chennai-wide accuracy or legal responsibility.

## Development checks

```sh
python -m unittest discover -s tests -v
```

Most tests use temporary databases and synthetic data. The PBF ingestion test runs only when `osmium` is installed; all declared dependencies are listed in `requirements.txt`.

## Pilot acceptance and repeat inspection

Run `python -m roadscan pilot-report` for live coverage, verified record counts, and the documentary contract controls in `data/validation/contract-controls.json`. The road controls use a separate manually reviewed source sample in `data/validation/road-controls.json`. The contract controls compare named parties, reviewed project-to-segment links and attribution responses for synthetic GPS observations. They are regression checks against documentary evidence, with field and independent holdout validation outstanding.

After an externally acknowledged complaint reaches `ACTION_TAKEN`, an operator can record a repeat inspection using `python -m roadscan inspect-complaint COMPLAINT_ID inspection.json evidence.jpg`. The JSON must contain `inspector`, `observed_at` (timezone included), `latitude`, `longitude`, and `result` (`REPAIRED` or `NOT_REPAIRED`). The original report and evidence are preserved with source hashes and referenced from the complaint event. To reopen an unresolved defect after resolution, use a new inspection with `NOT_REPAIRED`.

Open a consistent backup as the registry using `python -m roadscan --db backup.sqlite3 serve`. A backup includes documents, history, assessments, and complaint events.

The NHAI award and implementation reports dated March 2024 and October 2025 corroborate the Chennai Bypass major maintenance contractor, LoA date, approved amount and appointed date. They do not disclose the full signed defect-specific obligations or operative end date. The map shows this project separately from the concessionaire's routine maintenance.

### Road ownership and map detail

`python -m roadscan verify-municipal-vesting data/sources/tn-ulb-act-2023.pdf` preserves the official government Act and records corroborated municipal public-street vesting (Section 118) for verified GCC interior and bus route roads with municipal classification. Individual land title and statutory exceptions remain to be checked; private streets and other authority roads are handled separately. The map shows named authorities, ownership classification, contractor/project link status, award and contract dates, and available maintenance terms directly. Missing contract clauses remain unknown. The overview loads simplified visual geometry with gzip, uses spatial grid culling while panning or zooming, and retrieves precise selected road geometry on demand.

`python -m roadscan verify-itel-corridor data/sources/tnrdc-it-corridor.html` corroborates ITEL’s operating maintenance remit on reviewed GCC TNRDC-classified OMR segments in Phase I. The official project publication confirms the role; the signed agreement and operative dates remain outstanding.

### Expanded procurement and highway evidence

Run `python -m roadscan collect-gcc-project-details data/sources/gcc-project-details --workers 4` to retrieve the published detail for the completed road-project inventory. Original detail responses are cached and preserved in the database. Estimate and actual completion dates remain project-level facts; they do not establish the contractor's DLP. Run `python -m roadscan collect-gcc-contractor-histories data/sources/gcc-contractor-histories data/validation/gcc-contractor-sources.json --workers 4` for the known official contractor codes. Historic public work orders document executed work, commencement, duration and completion where published; they do not establish continuing maintenance responsibility. `match-project-roads` proposes road links by ward and name for review. The five 2026 award observations in `data/validation/gcc-2026-award-observations.json` remain pending review because the official tender download endpoint did not return the original PDFs.

`python -m roadscan corroborate-state-highways data/sources/tn-state-highways-gazette-2023.pdf` corroborates government highway classification from the September 2023 Gazette, GCC highway classification, and strongly aligned OSM route reference. It records candidate state maintenance jurisdiction and preserves the chainage range without asserting cadastral title or current delegation. `python -m roadscan extend-bypass-scope` extends the already verified concession scope to one further corroborated mainline segment using sampled geometry and the source-documented routine maintenance assignment.
