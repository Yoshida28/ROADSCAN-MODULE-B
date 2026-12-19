"""Reproducible, manually corroborated public contract and road-scope imports."""
from pathlib import Path

from .core import distance


def _pdf_text(path, pages):
    from PyPDF2 import PdfReader
    reader = PdfReader(str(path))
    return ' '.join(' '.join((reader.pages[page-1].extract_text() or '').split()) for page in pages)


def _pdf_source(db, root, filename, organization, url, pages, required, publication=None):
    path = root / filename
    text = _pdf_text(path, pages)
    folded = text.casefold()
    for phrase in required:
        if phrase.casefold() not in folded:
            raise ValueError(f'Missing expected evidence in {filename}: {phrase}')
    return db.add_document(path, organization, url, publication)


def import_raajmarg(db, source_directory):
    root = Path(source_directory)
    gazette = _pdf_source(db, root, 'india-gazette-2026-03-27-chennai-bypass-tot.pdf',
        'Ministry of Road Transport and Highways',
        'https://egazette.gov.in/WriteReadData/2026/271358.pdf', [4,5],
        ['Raajmarg 1 Projects Private Limited','32+600','17.03.2026','Maintenance'], '2026-03-27')
    nh16_gazette = _pdf_source(db, root, 'india-gazette-2026-03-27-nh16-tot.pdf',
        'Ministry of Road Transport and Highways',
        'https://egazette.gov.in/WriteReadData/2026/271373.pdf', [6],
        ['Raajmarg 1 Projects Private Limited','21.400','54.400','maintenance'], '2026-03-27')
    final = _pdf_source(db,root,'raajmarg-final-offer-document.pdf',
        'Raajmarg Infra Investment Trust (NHAI-sponsored)',
        'https://www.raajmarginfratrust.in/documents/investor-center/3.%20Final%20Offer%20Document.pdf',
        [169,185,200,202], ['March 31, 2041','April 1, 2026','May 30, 2028',
        'Agreements entered into','prompt repairs of potholes'], '2026-03-17')
    confirmation = _pdf_source(db,root,'raajmarg-official-2026-08-12-rfp.pdf',
        'Raajmarg Infra Investment Managers Private Limited',
        'https://raajmarginfratrust.in/documents/tenders/2026-08-12-internal-auditor-rfp.pdf',
        [5],['01.04.2026','15 years','Chennai Bypass','Chennai'], '2026-08-12')
    contractor = 'nhai:raajmarg-1-projects'
    records = [('contractor',contractor,{'name':'Raajmarg 1 Projects Private Limited',
        'identity_scope':'Named concessionaire in Ministry gazette; identity cross-checked with NHAI-sponsored trust disclosure',
        'registered_office_as_published':'G-5 & 6, Sector-10, Dwarka, New Delhi 110075',
        'source_page':4,'identity_source_ids':[gazette,confirmation]},gazette,'VERIFIED')]
    bypass = 'nhai:chennai-bypass-tot-2026'
    nh16 = 'nhai:chennai-tada-tot-2026'
    segments = {
        'gcc-road:94679:2': ['way/1451892604','way/1558796362'],
        'gcc-road:99768:4': ['way/1451892602','way/1558823057'],
        'gcc-road:99768:6': ['way/102454751'],
        'gcc-road:99768:12': ['way/78167601'],
    }
    reviewed_geometry=[]
    for segment_id, osm_ids in segments.items():
        segment = db.verified('segment',segment_id)
        if not segment:
            raise ValueError(f'Missing verified GCC segment {segment_id}')
        osm_rows = [db.get('osm', identity) for identity in osm_ids]
        if any(not row or row['payload'].get('highway') not in {'trunk','motorway'}
            or 'chennai bypass' not in row['payload'].get('name','').casefold()
            or row['payload'].get('oneway') != 'yes' for row in osm_rows):
            raise ValueError('Corroborating named mainline OSM ways changed')
        line = segment['payload']['geometry']
        maximum = max(min(distance(point,row['payload']['geometry']) for row in osm_rows) for point in line)
        if maximum > 8:
            raise ValueError(f'Geometry no longer corroborates {segment_id}')
        sources = sorted({gazette,final,*[row['source_id'] for row in osm_rows]})
        payload = segment['payload'] | {'maintenance_authority_id':'nhai','ownership_authority_id':'nhai',
            'authority_source_ids':sources,'authority_status':'VERIFIED',
            'authority_basis':'GCC named highway geometry, named one-way OSM main carriageway, and full-corridor Gazette S.O. 1611(E)',
            'mainline_osm_ids':osm_ids,'source_review_max_vertex_distance_m':round(maximum,2)}
        records.append(('segment',segment_id,payload,segment['source_id'],'VERIFIED'))
        reviewed_geometry.append(line)
    dates = {'agreement_signed_date':'2026-03-17','concession_start':'2026-04-01',
        'scheduled_concession_end':'2041-03-31','concession_period_years':15,
        'routine_maintenance_handover':'2026-04-01','major_maintenance_handover':'2028-05-30',
        'actual_completion_date':None,'defect_liability_status':'UNKNOWN','maintenance_status':'DOCUMENTED_ACTIVE',
        'date_source_ids':[final,confirmation],'date_source_pages':[169,185]}
    for project_id,source,source_page,name,chainage in [
        (bypass,gazette,4,'Chennai Bypass NH-32 and NH-48',{'start_km':0,'end_km':32.6}),
        (nh16,nh16_gazette,6,'Chennai–Tada NH-16',{'start_km':21.4,'end_km':54.4})]:
        data={'name':name,'issuing_authority_id':'nhai','category':'HIGHWAY_CONCESSION',
            'chainage':chainage,'scope_verified_from_gazette':True,'source_page':source_page}
        if project_id == bypass:
            data.update(segment_ids=list(segments),geometry={'type':'MultiLineString','coordinates':reviewed_geometry},
                geometry_coverage='Four source-reviewed GCC main-carriageway segments within the full 32.6 km concession')
            contract_dates=dates
        else:
            contract_dates=dates | {'major_maintenance_handover':None,'maintenance_status':'DOCUMENTED_CONCESSION_SCOPE'}
            data['scope_limitation']='Km 11.000–21.400 toll collection on behalf of NHAI is expressly excluded from this maintenance concession.'
        records.extend([('project',project_id,data,source,'VERIFIED'),
            ('contract',project_id,{'project_id':project_id,'contractor_id':contractor,'issuer_id':'nhai',
                'document_type':'EXECUTED_AGREEMENT_CONFIRMED_BY_GAZETTE_AND_FINAL_OFFER',
                'source_page':source_page,**contract_dates},source,'VERIFIED'),
            ('award',project_id,{'project_id':project_id,'contract_id':project_id,'contractor_id':contractor,
                'role':'AWARDED','award_source_id':source,'award_date':'2026-03-17',
                'source_page':source_page,'verification_basis':'Gazette expressly confirms entered agreement'},source,'VERIFIED')])
    obligation={'type':'ROUTINE_MAINTENANCE','contract_id':bypass,'project_id':bypass,'contractor_id':contractor,
        'start':'2026-04-01','end':'2041-03-31','end_type':'SCHEDULED_CONCESSION_END',
        'defect_categories':['pothole','crack','pavement_crack','damaged_drain','road_marking','road_sign','street_light'],
        'description':'Routine upkeep of the project highway including timely pothole, crack, drainage and traffic-control repairs. Concessionaire may discharge the duty through its maintenance contractor.',
        'document_type':'EXECUTED_CONTRACT_SUMMARY','verification_status':'VERIFIED',
        'source_id':final,'source_page':202,'supporting_source_ids':[gazette,confirmation],
        'handover_source_page':185,'transitional_support':'NHAI supports tolling and O&M during first 30 months; separate major maintenance handover scheduled 30 May 2028.',
        'legal_responsibility_scope':'Contractual maintenance duty; evidence does not determine the cause of a particular defect or identify the onsite repair subcontractor.'}
    records.append(('obligation',bypass+':routine',obligation,final,'VERIFIED'))
    for segment_id,geometry in zip(segments,reviewed_geometry):
        records.append(('assignment',bypass+':'+segment_id,{'project_id':bypass,'contract_id':bypass,
            'award_id':bypass,'segment_id':segment_id,'contractor_id':contractor,'authority_id':'nhai',
            'role':'AWARDED','geometry':geometry,'award_source_id':gazette,
            'obligation_ids':[bypass+':routine'],'obligations':[obligation]},final,'VERIFIED'))
    major_party='nhai:babuji-chennai-bypass-published'
    major='nhai:chennai-bypass-major-maintenance'
    records.extend([('contractor',major_party,{'name':'Babuji Civil Construction',
        'identity_scope':'Named existing major-maintenance contractor in executed-offer disclosure; registration unverified'},final,'VERIFIED'),
        ('project',major,{'name':'Chennai Bypass major maintenance (existing EPC)','category':'MAJOR_MAINTENANCE',
            'issuing_authority_id':'nhai','chainage':{'start_km':0,'end_km':32.6},'source_page':185},final,'VERIFIED'),
        ('contract',major,{'project_id':major,'contractor_id':major_party,'maintenance_type':'MAJOR_MAINTENANCE',
            'scheduled_handover':'2028-05-30','actual_start_date':None,'maintenance_status':'DOCUMENTED_SCOPE_DATES_INCOMPLETE',
            'source_page':185},final,'VERIFIED'),
        ('award',major,{'project_id':major,'contract_id':major,'contractor_id':major_party,
            'role':'EXECUTING','source_page':185,'award_source_id':final},final,'VERIFIED'),
        ('obligation',major+':major',{'type':'MAJOR_MAINTENANCE','contract_id':major,'contractor_id':major_party,
            'scheduled_handover':'2028-05-30','start':None,'verification_scope':'Existing major maintenance scope and scheduled handover published; detailed work and commencement unavailable',
            'source_id':final,'source_page':185},final,'VERIFIED')])
    db.put_many(records)
    return {'verified_mainline_segments':len(segments),'verified_routine_maintenance_contract':bypass,
            'verified_concession_contracts':2,'documented_major_maintenance_contract':major}


def import_race_course(db, source_directory):
    root = Path(source_directory)
    resolution = _pdf_source(db,root,'gcc-council-resolution-2024-07-30.pdf','Greater Chennai Corporation',
        'https://chennaicorporation.gov.in/council/resolution/Council%20Resolution%2030.07.2024.pdf',
        [183,184],['T.M. Subramaniyan','Chakrapani','Letter of Acceptance'],'2024-07-30')
    # Page 2 is a scanned government notice; visually checked against the rendered original.
    bulletin = db.add_document(root/'gcc-tender-bulletin-2024-01-25.pdf','Greater Chennai Corporation',
        'https://www.chennaicorporation.gov.in/tender-bulletin/tenderBulletin/2024/20240125.pdf','2024-01-25')
    segment=db.verified('segment','gcc-road:91084:1')
    if not segment:
        raise ValueError('Missing official Race Course Road geometry')
    geometry=segment['payload']['geometry']
    junctions=[db.get('osm','way/1039240343'),db.get('osm','way/23641764')]
    if any(not row for row in junctions) or distance(geometry[0],junctions[0]['payload']['geometry'])>15 or distance(geometry[-1],junctions[1]['payload']['geometry'])>15:
        raise ValueError('Race Course Road endpoint correspondence requires renewed review')
    source_ids=[resolution,bulletin,*sorted({row['source_id'] for row in junctions})]
    project='gcc:race-course-mega-street-250-2024'
    contractor='gcc-res250-2024:tm-subramaniyan'
    data=segment['payload'] | {'maintenance_authority_id':'gcc','authority_source_ids':source_ids,
        'authority_status':'VERIFIED','authority_basis':'GCC BRR road inventory and council-ratified works scope; both route endpoints corroborated by OSM'}
    db.put_many([
        ('segment',segment['id'],data,segment['source_id'],'VERIFIED'),
        ('contractor',contractor,{'name':'T.M. Subramaniyan & Co','identity_scope':'Named in council resolution 250/2024','source_page':184},resolution,'VERIFIED'),
        ('tender',project,{'title':'Redevelopment of Race Course Road from Guindy Bridge to Chakrapani Street junction','file_reference':'S.P.D.C.No.B1/0291/2023','publication_date':'2024-01-25','submission_deadline':'2024-02-29T15:00:00+05:30','estimated_value_inr':175067000,'issuing_authority_id':'gcc','source_page':2,'verification_basis':'Visually checked original scanned tender notice'},bulletin,'VERIFIED'),
        ('project',project,{'name':'Race Course Road Mega Streets redevelopment','issuing_authority_id':'gcc','category':'ROAD_REDEVELOPMENT',
            'segment_ids':[segment['id']],'geometry':geometry,'ward':'172','zone':'13','scope_source_ids':source_ids,
            'scope_basis':'Guindy Bridge and Chakrapani Street junction endpoints correspond to official GIS road 91084; separate interior road excluded'},resolution,'VERIFIED'),
        ('contract',project,{'project_id':project,'contractor_id':contractor,'issuer_id':'gcc','file_reference':'S.P.D.C.No.B1/0291/2023',
            'accepted_value_inr':168784530,'maintenance_status':'UNKNOWN','source_page':184},resolution,'VERIFIED'),
        ('award',project,{'project_id':project,'contract_id':project,'contractor_id':contractor,'tender_id':project,
            'role':'AWARDED','award_source_id':resolution,'source_page':184,'award_basis':'Council ratified tender approval and issuance of LoA'},resolution,'VERIFIED'),
        ('assignment',project+':'+segment['id'],{'project_id':project,'contract_id':project,'contractor_id':contractor,
            'award_id':project,'segment_id':segment['id'],'authority_id':'gcc','role':'AWARDED','geometry':geometry,
            'award_source_id':resolution,'obligations':[]},resolution,'VERIFIED')])
    return {'verified_project_scope':project,'verified_segment':segment['id'],'maintenance_status':'UNKNOWN'}


def import_nhai_reports(db, source_directory):
    root=Path(source_directory)
    awarded=_pdf_source(db,root,'nhai-awarded-2023-24.pdf','National Highways Authority of India',
        'https://nhai.gov.in/nhai/sites/default/files/mix_file/awarded_year_2023_24_01-01-2024.pdf',
        [5,6],['Lucky Associates','Sai Balaji','J Kumar Infra','31/07/2023'],'2024-01-01')
    jan=_pdf_source(db,root,'nhai-jan2025-completed-pcc.pdf','National Highways Authority of India',
        'https://nhai.gov.in/nhai/sites/default/files/mix_file/Completed_PCC_PCOD_jan25.pdf',
        [117,125],['Gurumurthy','Lucky Associates'],'2025-01-01')
    apr=_pdf_source(db,root,'nhai-completed-2025-04.pdf','National Highways Authority of India',
        'https://nhai.gov.in/nhai/sites/default/files/mix_file/Completed_PCC_PCOD_04-2025.pdf',
        [144],['Lucky Associates','01/11/2023'],'2025-04-01')
    dec=_pdf_source(db,root,'nhai-completed-2026-12-01.pdf','National Highways Authority of India',
        'https://nhai.gov.in/nhai/sites/default/files/mix_file/Completed_01-12-2026.pdf',
        [15,151,165],['Muthuram','NSPR Constructions','VMI Constructions'],'2026-12-01')
    records=[]
    # Published awards for the elevated project are on the future elevated structure, not the roads underneath.
    for package,km1,km2,name,amount,page in [
        (1,-.342,4.604,'J. Kumar Infra Projects limited in JV with AzVirat Limited liability company',915,6),
        (2,4.604,9.700,'J Kumar Infra Projects Ltd.',1015,6),
        (3,9.700,14.185,'J Kumar Infra Projects Ltd.',865,6),
        (4,14.185,20.593,'J. Kumar Infra Projects limited in JV with AzVirat Limited liability company',775,5)]:
        project=f'nhai:port-maduravoyal-pkg-{package}'
        contractor='nhai:port-corridor-jkumar-jv' if package in (1,4) else 'nhai:port-corridor-jkumar'
        records.extend([('contractor',contractor,{'name':name,'identity_scope':'NHAI published award name; JV retained separately'},awarded,'VERIFIED'),
            ('project',project,{'name':f'Chennai Port–Maduravoyal elevated corridor package {package}',
             'category':'ELEVATED_ROAD_CONSTRUCTION','chainage':{'start_km':km1,'end_km':km2},
             'issuing_authority_id':'nhai','source_page':page},awarded,'VERIFIED'),
            ('contract',project,{'project_id':project,'contractor_id':contractor,'issuer_id':'nhai',
             'accepted_value_inr':amount*10000000,'loa_date':'2023-07-31','mode':'EPC','maintenance_status':'UNKNOWN',
             'source_page':page},awarded,'VERIFIED'),
            ('award',project,{'project_id':project,'contract_id':project,'contractor_id':contractor,'role':'AWARDED',
             'award_source_id':awarded,'award_date':'2023-07-31','source_page':page},awarded,'VERIFIED')])
    # Separate records for contradictory dated O&M observations; preserve both instead of choosing silently.
    scopes = {
      'ennore': {'name':'Ennore Expressway and port-connectivity road O&M','chainages':[
          {'road':'Ennore Expressway','start_km':0,'end_km':7.538},
          {'road':'Manali Oil Refinery Road','start_km':0,'end_km':5.6},
          {'road':'Thiruvottiyur–Ponneri–Panchetti Road','start_km':4.5,'end_km':13.5},
          {'road':'Inner Ring Road','start_km':18,'end_km':25}]},
      'tada':{'name':'Chennai–Tada NH-5 O&M Km 11.000–21.400','chainages':[{'road':'NH-5/NH-16','start_km':11,'end_km':21.4}]},
      'tirupati':{'name':'Tirupati Tiruttani Chennai NH-205 O&M','chainages':[]}
    }
    observations=[
      ('ennore','lucky','Lucky Associates',awarded,5,'2023-09-15','2023-11-01','2025-04-01','AWARDED',[jan,apr]),
      ('ennore','vmi','VMI Constructions',dec,165,'2025-01-15','2023-11-01','2026-12-01','AWARDED',[]),
      ('tada','sai','Sai Balaji constructions',awarded,5,'2023-06-16',None,None,'AWARDED',[]),
      ('tada','gurumurthy','Gurumurthy Engineering Enterprises',jan,117,None,'2023-07-27','2025-01-01','EXECUTING',[]),
      ('tada','nspr','NSPR Constructions (India) Pvt. Ltd.',dec,151,'2025-09-12','2023-07-27','2026-12-01','AWARDED',[]),
      ('tirupati','muthuram','Muthuram Enterprises',dec,15,'2026-07-29','2026-09-24','2026-12-01','AWARDED',[]),
    ]
    for scope,key,name,source,page,loa,start,observed,role,supplementary in observations:
        project='nhai:om:'+scope
        contractor='nhai:published-om:'+key
        contract=project+':'+key
        scope_data=scopes[scope]
        records.append(('contractor',contractor,{'name':name,'identity_scope':'NHAI dated award or project report name'},source,'VERIFIED'))
        records.append(('contract',contract,{'project_id':project,'contractor_id':contractor,'issuer_id':'nhai',
            'loa_date':loa,'appointed_date_as_reported':start,'reported_as_of':observed,'maintenance_status':'UNKNOWN_CURRENT_TERM',
            'source_page':page,'supporting_source_ids':supplementary,'chainages':scope_data['chainages'],
            'date_conflict':bool(loa and start and start<loa)},source,'VERIFIED'))
        records.append(('award',contract,{'project_id':project,'contract_id':contract,'contractor_id':contractor,
            'role':role,'award_source_id':source,'award_date':loa,'source_page':page},source,'VERIFIED'))
        records.append(('obligation',contract+':reported-om',{'type':'OPERATION_AND_MAINTENANCE',
            'contract_id':contract,'contractor_id':contractor,'project_id':project,'source_id':source,
            'source_page':page,'reported_as_of':observed,'appointed_date_as_reported':start,
            'scope':scope_data['chainages'],'contractual_expiry_date':None,'defect_specific_status':'UNKNOWN',
            'verification_scope':'Official report documents O&M assignment; current defect-specific clause and expiry unavailable',
            'supporting_source_ids':supplementary},source,'VERIFIED'))
    for key,p in scopes.items():
        relevant=[x for x in observations if x[0]==key]
        # The exact project name and route scope are documented, but party and start-date discrepancies affect liability.
        source=relevant[-1][3]
        records.append(('project','nhai:om:'+key,p|{'category':'MAINTENANCE','issuing_authority_id':'nhai',
            'reported_assignments':[f'nhai:om:{key}:{x[1]}' for x in relevant],
            'scope_status':'CONFLICTED_PARTY_HISTORY' if len(relevant)>1 else 'CHAINAGE_SCOPE_INCOMPLETE',
            'source_ids':sorted({x[3] for x in relevant})},source,'CONFLICTED' if len(relevant)>1 else 'VERIFIED'))
    db.put_many(records)
    return {'elevated_corridor_awards':4,'om_observations':len(observations),'conflicting_om_scopes':2}


def import_tnrdc_report(db, root):
    from bs4 import BeautifulSoup

    root=Path(root)
    path=root/'tnrdc-ongoing-projects.html'
    text=' '.join(BeautifulSoup(path.read_bytes(),'html.parser').get_text(' ',strip=True).split()).casefold()
    for phrase in ('arrangement spanning 31 years','17½ years of operation & maintenance',
                   'gvr ashoka chennai orr ltd','responsible for project implementation, operations and maintenance'):
        if phrase.casefold() not in text:
            raise ValueError(f'Missing TNRDC report evidence: {phrase}')
    source=db.add_document(path,'Tamil Nadu Road Development Company','https://tnrdc.com/ongoing-projects/')
    contact=db.add_document(root/'tnrdc-contact.html','Tamil Nadu Road Development Company','https://tnrdc.com/contact-us/')
    records=[('authority','tnrdc',{'name':'Tamil Nadu Road Development Company Limited',
        'official_website':'https://tnrdc.com/','public_contact_website':'https://tnrdc.com/contact-us/',
        'public_email':'office@tnrdc.com'},contact,'VERIFIED')]
    projects=[
     ('ecr','East Coast Road original concession','Tamil Nadu Road Development Company Limited','Kudimiyandithoppu to Koonimedu','2000-12-22',31,None),
     ('corr1','Chennai Outer Ring Road Phase I','GMR Outer Ring Road Private Limited','Vandalur to Nemilichery',None,20,17.5),
     ('corr2','Chennai Outer Ring Road Phase II','GVR Ashoka Chennai ORR Ltd.','Nemilichery to Minjur',None,20,17.5),
     ('itel','Rajiv Gandhi Salai IT Corridor Phase I','IT Expressway Ltd.','Madhya Kailash Temple Junction to Siruseri',None,None,None),
    ]
    for key,name,party,scope,signed,period,om_years in projects:
        project='tnrdc:'+key; contractor=project+':party'
        records.extend([('contractor',contractor,{'name':party,'identity_scope':'Named in TNRDC official project publication'},source,'VERIFIED'),
            ('project',project,{'name':name,'category':'ROAD_OPERATION_MAINTENANCE','scope_as_published':scope,
             'issuing_authority_id':'tn-highways','source_section':key},source,'VERIFIED'),
            ('contract',project,{'project_id':project,'contractor_id':contractor,'agreement_signed_date':signed,
             'concession_period_years':period,'maintenance_period_years':om_years,
             'actual_maintenance_commencement':None,'actual_maintenance_expiry':None,
             'maintenance_status':'DOCUMENTED_SCOPE_CURRENT_DATES_UNCONFIRMED'},source,'VERIFIED'),
            ('award',project,{'project_id':project,'contract_id':project,'contractor_id':contractor,
             'role':'EXECUTING' if key=='itel' else 'AWARDED','award_source_id':source},source,'VERIFIED'),
            ('obligation',project+':om',{'type':'OPERATION_AND_MAINTENANCE','project_id':project,'contract_id':project,
             'contractor_id':contractor,'scope_as_published':scope,'concession_period_years':period,
             'maintenance_period_years':om_years,'source_id':source,
             'verification_scope':'Official TNRDC publication reports the agreement/maintenance role; exact operative dates and amendments require documents'},source,'VERIFIED')])
    db.put_many(records)
    return {'documented_concession_or_maintenance_roles':len(projects)}


def import_complete_streets_package2(db, source_directory):
    """Record a council-ratified selection, pending the issued LoA and agreement."""
    source = _pdf_source(db, Path(source_directory), 'gcc-council-resolution-2024-10-29.pdf',
        'Greater Chennai Corporation',
        'https://chennaicorporation.gov.in/council/resolution/Council%20Resolution%2029.10.2024.pdf',
        [152, 154], ['442/2024', 'S.P.D.C.No.B1/1376/2023', 'Mars Construction',
        '44,68,76,562', 'Letter of Acceptance', 'Tollgate Metro Station'], '2024-10-29')
    project = 'gcc:complete-streets-pkg2-442-2024'
    contractor = 'gcc-res442-2024:mars-construction'
    file_reference = 'S.P.D.C.No.B1/1376/2023'
    db.put_many([
        ('contractor', contractor, {'name': 'Mars Construction', 'identity_scope': 'Name as published in council resolution 442/2024', 'source_page': 152}, source, 'VERIFIED'),
        ('project', project, {'name': 'Complete Streets Package 2: Thiruvotriyur High Road and Arunachaleswar Koil Street',
            'category': 'ROAD_REDEVELOPMENT', 'issuing_authority_id': 'gcc', 'zone': '4', 'divisions': ['39', '40'],
            'scope_as_published': ['Thiruvotriyur High Road: Tollgate Metro to New Washermanpet Metro',
                'Arunachaleswar Koil Street: New Washermanpet Metro to QQ Scheme Road'],
            'scope_status': 'DOCUMENTED_ENDPOINTS_GEOMETRY_PENDING', 'source_page': 152}, source, 'VERIFIED'),
        ('tender', project, {'title': 'Complete Streets Package 2', 'file_reference': file_reference,
            'issuing_authority_id': 'gcc', 'department': 'Special Project Department', 'zone': '4',
            'submission_deadline': '2024-06-24', 'estimated_value_inr': 425716439, 'source_page': 152}, source, 'VERIFIED'),
        ('award', project, {'project_id': project, 'contractor_id': contractor, 'tender_id': project,
            'role': 'SELECTED', 'accepted_value_inr': 446876562, 'award_source_id': source, 'source_page': 154,
            'approval_date': '2024-10-29', 'award_basis': 'Council ratified tender approval and authorization to issue LoA; issued LoA and signed agreement not available',
            'maintenance_status': 'UNKNOWN'}, source, 'VERIFIED'),
    ])
    candidates = []
    for road_id, name, ward in [('gcc-road:4185', 'Thiruvetriyur High Road', '039'),
        ('gcc-road:039_NA_02', 'Arunachala Easwarar Koil Street', '039'),
        ('gcc-road:4090', 'Arunachala Easwarar Koil Street', '039'),
        ('gcc-road:8319', 'Arunachaleswar Koil Street', '040')]:
        road = db.verified('road', road_id)
        if not road or road['payload'].get('name') != name or str(road['payload'].get('ward')) != ward:
            continue
        candidates.append(('match', f'project:{project}:{road_id}', {'match_type': 'PROJECT_ROAD',
            'project_id': project, 'road_id': road_id, 'criteria': {'reviewed_name_variant': True, 'ward_match': True},
            'project_source_id': source, 'road_source_id': road['source_id'],
            'reviewer_notes': 'Council title and wards corroborate candidate road identity; precise station/junction limits and executed contract remain unverified.'}, source, 'PENDING_REVIEW'))
    db.put_many(candidates, preserve_reviewed_matches=True)
    return {'verified_selection': project, 'maintenance_status': 'UNKNOWN', 'road_candidates': len(candidates)}


def import_bypass_major_award(db, source_directory):
    """Corroborate the existing major-maintenance record with NHAI award and progress reports."""
    root = Path(source_directory)
    award = _pdf_source(db, root, 'nhai-bypass-major-award-2024.pdf', 'National Highways Authority of India',
        'https://nhai.gov.in/nhai/sites/default/files/mix_file/Project_Award_FY_2023-24_01-03-2024.pdf',
        [16], ['Chennai Bypass', '32.600', 'Babuji Civil Construction', '57.72', '23/01/2024'], '2024-03-01')
    progress = _pdf_source(db, root, 'nhai-bypass-major-progress-2025.pdf', 'National Highways Authority of India',
        'https://nhai.gov.in/nhai/sites/default/files/mix_file/Under_construction_oct2025.pdf',
        [133], ['Chennai Bypass', 'Babuji Civil Construction', '23/01/2024', '03/05/2024'], '2025-10-01')
    project = 'nhai:chennai-bypass-major-maintenance'
    parent = db.verified('project', 'nhai:chennai-bypass-tot-2026')
    if not parent:
        raise ValueError('Reviewed Chennai Bypass geometry must be imported first')
    updates = {'project': {'segment_ids': parent['payload']['segment_ids'], 'geometry': parent['payload']['geometry'],
                          'scope_source_ids': [award, progress, parent['source_id']],
                          'geometry_coverage': 'Source-reviewed GCC carriageway segments within the same 0–32.6 km corridor'},
               'contract': {'loa_date': '2024-01-23', 'actual_start_date': '2024-05-03', 'accepted_value_inr': 577200000,
                            'mode_as_published': 'Item Rate', 'supporting_source_ids': [award, progress],
                            'maintenance_status': 'DOCUMENTED_MAJOR_MAINTENANCE_DEFECT_CLAUSES_UNKNOWN'},
               'award': {'role': 'AWARDED', 'award_date': '2024-01-23', 'accepted_value_inr': 577200000,
                         'award_source_id': award, 'award_source_page': 16, 'supporting_source_ids': [progress]},
               'obligation': {'start': '2024-05-03', 'start_source_id': progress, 'start_source_page': 133,
                              'verification_scope': 'Official NHAI reports establish project award and start date; no signed defect-specific clauses or confirmed operative end date',
                              'supporting_source_ids': [award, progress]}}
    records = []
    for kind, fields in updates.items():
        identity = project+':major' if kind == 'obligation' else project
        prior = db.verified(kind, identity)
        if not prior:
            raise ValueError(f'Missing existing verified {kind} {identity}')
        records.append((kind, identity, prior['payload'] | fields, prior['source_id'], 'VERIFIED'))
    db.put_many(records)
    return {'verified_award': project, 'loa_date': '2024-01-23', 'start_date': '2024-05-03',
            'defect_specific_obligation': 'UNKNOWN'}


def verify_itel_corridor(db, path):
    """Corroborate the published ITEL operating remit on classified Phase-I GCC road geometry."""
    from bs4 import BeautifulSoup
    from .core import lines

    text = ' '.join(BeautifulSoup(Path(path).read_bytes(), 'html.parser').get_text(' ', strip=True).casefold().split())
    if not all(phrase in text for phrase in ('responsible for project implementation, operations and maintenance of it corridor',
                                             'madhya kailash temple junction', 'siruseri')):
        raise ValueError('Official IT Corridor operating scope is missing')
    project = db.verified('project', 'tnrdc:itel')
    if not project:
        raise ValueError('Import the verified TNRDC project evidence first')
    source = db.add_document(path, 'Tamil Nadu Road Development Company', 'https://tnrdc.com/it-corridor-project/')
    db.put('authority', 'itel', {'name': 'IT Expressway Limited (ITEL)', 'role': 'Published IT Corridor operating and maintenance entity',
           'managing_associate_id': 'tnrdc', 'official_website': 'https://itel.tnrdc.com/',
           'verification_scope': 'Published corridor management role; contract-specific defect obligations and operative dates require additional evidence'}, source, 'VERIFIED')
    records, segment_ids, geometry = [], [], []
    for row in db.search('segment'):
        p = row['payload']
        if row['status'] != 'VERIFIED' or p.get('type_as_published') != 'TNRDC' or p.get('road_id') not in {'gcc-road:78449', 'gcc-road:98016'}:
            continue
        if p.get('name') not in {'Rajiv Gandhi Salai', 'Rajiv Gandhi Salai(OMR)'} or str(p.get('ward')) not in {'178', '199'}:
            continue
        shape = lines(p['geometry'])
        if not all(80.22 <= x <= 80.26 and 12.87 <= y <= 13.0 for line in shape for x, y in line):
            continue
        if p.get('maintenance_authority_id') not in (None, 'itel'):
            continue
        data = p | {'maintenance_authority_id': 'itel', 'authority_status': 'VERIFIED', 'authority_source_ids': [source, row['source_id']],
                    'authority_basis': 'Official GCC TNRDC-classified OMR segments in reviewed Phase-I corridor plus TNRDC published ITEL operating remit',
                    'public_maintenance_duty': 'ITEL is the documented corridor operation and maintenance entity; signed work-specific clauses and operative term remain unavailable.'}
        records.append(('segment', row['id'], data, row['source_id'], 'VERIFIED'))
        segment_ids.append(row['id']); geometry.extend(shape)
    if not segment_ids:
        raise ValueError('No corroborated Phase-I road geometry found')
    payload = project['payload'] | {'segment_ids': sorted(segment_ids), 'geometry': {'type': 'MultiLineString', 'coordinates': geometry},
        'scope_source_ids': [source, project['source_id']], 'geometry_coverage': 'Reviewed GCC TNRDC-classified portions of Phase-I only'}
    records.append(('project', project['id'], payload, project['source_id'], 'VERIFIED'))
    db.put_many(records)
    return {'verified_operating_authority_segments': len(segment_ids), 'project_id': project['id']}


def extend_reviewed_bypass_scope(db):
    """Extend the concession only where the named GCC mainline is fully corroborated."""
    from .core import lines, distance
    identity = 'gcc-road:99768:2'
    project_id = 'nhai:chennai-bypass-tot-2026'
    major_id = 'nhai:chennai-bypass-major-maintenance'
    segment = db.verified('segment',identity)
    parent = db.verified('segment','gcc-road:99768:12')
    project = db.verified('project',project_id)
    major = db.verified('project',major_id)
    template = db.verified('assignment',project_id+':gcc-road:99768:12')
    if not all((segment,parent,project,major,template)) or segment['payload'].get('name') != 'Chennai Bypass':
        raise ValueError('Missing reviewed concession and mainline segment')
    if identity in project['payload'].get('segment_ids',[]):
        return {'new_verified_assignments':0}
    ways = [db.get('osm',x) for x in ('way/78167601','way/1451892604')]
    if any(not way or way['status'] in {'REJECTED','EXPIRED','CONFLICTED'} or way['payload'].get('highway') not in {'trunk','motorway'} or way['payload'].get('oneway')!='yes' or 'chennai bypass' not in way['payload'].get('name','').casefold() for way in ways):
        raise ValueError('Mainline OSM evidence changed')
    max_distance = 0
    for line in lines(segment['payload']['geometry']):
        for a,b in zip(line,line[1:]):
            steps=max(1,int(max(abs(b[0]-a[0]),abs(b[1]-a[1]))*111000/12)+1)
            for i in range(steps+1):
                point=[a[0]+(b[0]-a[0])*i/steps,a[1]+(b[1]-a[1])*i/steps]
                max_distance=max(max_distance,min(distance(point,w['payload']['geometry']) for w in ways))
    if max_distance>8:
        raise ValueError('Mainline geometry cannot be fully corroborated')
    p=segment['payload'] | {key:parent['payload'][key] for key in ('maintenance_authority_id','ownership_authority_id','authority_status','authority_basis')}
    p.update(authority_source_ids=sorted({*parent['payload']['authority_source_ids'],*[w['source_id'] for w in ways]}),
        mainline_osm_ids=[w['id'] for w in ways],source_review_max_vertex_distance_m=round(max_distance,2))
    records=[('segment',identity,p,segment['source_id'],'VERIFIED')]
    for r in (project,major):
        payload=r['payload'] | {'segment_ids':r['payload']['segment_ids']+[identity],
            'geometry':{'type':'MultiLineString','coordinates':r['payload']['geometry']['coordinates']+lines(p['geometry'])},
            'geometry_coverage':'Five reviewed GCC mainline carriageway segments within the full declared corridor'}
        records.append(('project',r['id'],payload,r['source_id'],'VERIFIED'))
    assignment=template['payload'] | {'segment_id':identity,'geometry':p['geometry']}
    records.append(('assignment',project_id+':'+identity,assignment,template['source_id'],'VERIFIED'))
    db.put_many(records)
    return {'new_verified_assignments':1,'max_sample_distance_m':round(max_distance,2)}
