"""Documented official GCC package awards and their evidence scope."""
import hashlib
import re


def parse_resolution_rows(pages):
    expression = re.compile(
        r'\b(\d+)\s+(B3/\d+/2020)(?:\s*-\s*(\d+))?\s+'
        r'((?:[IVX]+|\d+)(?:\s*[,&]\s*(?:[IVX]+|\d+))*)\s+'
        r'(.+?)\s+(\d{7,}(?:\.\d+)?)\s*(?=\n|$)', re.DOTALL)
    result = []
    for page, text in pages.items():
        for match in expression.finditer(text):
            package, file, suffix, zones, name, amount = match.groups()
            name = ' '.join(name.split())
            result.append({'package_number':package,'file_reference':file+(f'-{suffix}' if suffix else ''),
                'zones_as_published':' '.join(zones.split()),'contractor_name':name,
                'accepted_value_inr':amount,'document_page':page,'extracted_text':' '.join(match.group().split())})
    return result


def import_resolution_awards(db, rows, source):
    if not db.has_document(source):
        raise ValueError('Original council resolution is required')
    records = []
    parties = set()
    for row in rows:
        party = 'gcc-res730:' + hashlib.sha256(row['contractor_name'].casefold().encode()).hexdigest()[:16]
        reference = f"gcc-res730:{row['file_reference']}:package-{row['package_number']}"
        category = 'BUS_ROUTE_ROAD_IMPROVEMENT' if '/4635/' in reference else 'INTERIOR_ROAD_IMPROVEMENT'
        common = {'source_page':row['document_page'],'resolution_number':'730/2021',
                  'resolution_date':'2021-09-26','verification_basis':'GCC council resolution confirms issued LoAs and executed agreements'}
        if party not in parties:
            records.append(('contractor',party,{'name':row['contractor_name'],
                'identity_scope':'Display name in official council resolution; registration and cross-source identity require review',
                **common},source,'VERIFIED'))
            parties.add(party)
        records.append(('tender',reference,{'file_reference':row['file_reference'],'package_number':row['package_number'],
            'issuing_authority_id':'gcc','zones_as_published':row['zones_as_published'],'category':category,
            **common},source,'VERIFIED'))
        records.append(('project',reference,{'name':f"{category.replace('_',' ').title()} package {row['package_number']}",
            'file_reference':row['file_reference'],'zones_as_published':row['zones_as_published'],
            'category':category,'issuing_authority_id':'gcc','project_status':'IN_PROGRESS_AS_OF_RESOLUTION',
            **common},source,'VERIFIED'))
        records.append(('contract',reference,{'project_id':reference,'contractor_id':party,'issuer_id':'gcc',
            'file_reference':row['file_reference'],'accepted_value_inr':row['accepted_value_inr'],
            'agreement_executed_as_reported':True,'scheduled_completion_date':'2021-11-18',
            'extension':{'from':'2021-08-19','to':'2021-11-18','source_page':79},
            'actual_completion_date':None,'maintenance_status':'UNKNOWN',**common},source,'VERIFIED'))
        records.append(('award',reference,{'project_id':reference,'contract_id':reference,'contractor_id':party,
            'tender_id':reference,'role':'AWARDED','award_source_id':source,
            'award_date':None,'loa_dates_reported_for_group':['2020-12-31','2021-02-19'],
            'accepted_value_inr':row['accepted_value_inr'],'source_extract':row['extracted_text'],
            **common},source,'VERIFIED'))
    db.put_many(records)
    return {'awards':len(rows),'published_party_names':len(parties)}


def import_council_pdf(db, path, url):
    from PyPDF2 import PdfReader

    reader = PdfReader(str(path))
    pages = {i+1:reader.pages[i].extract_text() or '' for i in (76,77)}
    if 'Resolution No.730/2021' not in pages[77] or 'executed the Agreement' not in pages[77]:
        raise ValueError('Expected GCC Resolution 730/2021')
    rows = parse_resolution_rows(pages)
    if len(rows) != 63:
        raise ValueError(f'Expected 63 published award rows; parsed {len(rows)}')
    source = db.add_document(path,'Greater Chennai Corporation',url,'2021-09-26')
    return import_resolution_awards(db,rows,source)


def import_indexed_award_observations(db, manifest, directory):
    """Retain official indexed award observations pending original-file retrieval."""
    import json
    from pathlib import Path
    from urllib.parse import urlparse
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    records = []
    for item in json.loads(Path(manifest).read_text()):
        url = item['source_url']
        if urlparse(url).hostname != 'tntenders.gov.in' or item['source_archive_status'] != 'INDEXED_OFFICIAL_DOCUMENT_ORIGINAL_DOWNLOAD_UNAVAILABLE':
            raise ValueError('Expected official indexed award observation')
        project = 'gcc-indexed:' + item['file_reference']
        contractor = 'gcc-indexed:' + hashlib.sha256(item['contractor_name'].casefold().encode()).hexdigest()[:16]
        path = directory / (item['file_reference'].replace('/','-') + '.json')
        path.write_text(json.dumps(item,indent=2)+'\n')
        source = db.add_document(path, 'ROADSCAN reviewed official Tamil Nadu tender portal observation', url)
        common = {'source_archive_status': item['source_archive_status'], 'review_notes': item['review_notes']}
        status = 'PENDING_REVIEW'
        records.extend([
            ('contractor',contractor,{'name':item['contractor_name'],**common},source,status),
            ('project',project,{'name':item['name'],'division':item['ward'],'zone':item['zone'],'category':'ROAD_CUT_RESTORATION','issuing_authority_id':'gcc',**common},source,status),
            ('contract',project,{'project_id':project,'contractor_id':contractor,'file_reference':item['file_reference'],
                'work_period_months':item['work_period_months'],'accepted_value_inr':item['accepted_value_inr'],
                'maintenance_status':'UNKNOWN','agreement_signed_date':None,**common},source,status),
            ('award',project,{'project_id':project,'contract_id':project,'contractor_id':contractor,'role':'AWARDED',
                'award_date':item['letter_date'],'approval_date':item['acceptance_date'],'accepted_value_inr':item['accepted_value_inr'],
                'award_source_id':source,**common},source,status)])
    # Recollection must not downgrade any independently verified source revision.
    db.put_many([r for r in records if not db.verified(r[0],r[1])])
    # Explicitly reviewed name variants from the official GCC road inventory; these are candidates, not scope verification.
    candidates = 0
    for reference, road_id, ward, name in [
        ('B4/6474-29/2025','gcc-road:81695','194','MAHATMA GANDHI NAGAR 1ST MAIN ROAD'),
        ('B1/6433-18/2025','gcc-road:82779','195','AAZHKANDESWARAR NAGAR MAIN ROAD'),
        ('B1/6433-19/2025','gcc-road:97578','195','Aazhkandeswarar Nagar Rajeshwari Street')]:
        project_id = 'gcc-indexed:Z.O.XV.C.NO.' + reference
        project, road = db.get('project',project_id), db.verified('road',road_id)
        if not project or not road or str(road['payload'].get('ward')).lstrip('0') != ward or road['payload'].get('name') != name:
            continue
        db.put_many([('match',f'project:{project_id}:{road_id}',{'match_type':'PROJECT_ROAD','project_id':project_id,'road_id':road_id,
            'criteria':{'reviewed_name_variant':True,'ward_match':True},'project_source_id':project['source_id'],'road_source_id':road['source_id'],
            'reviewer_notes':'Official indexed road-cut award and GCC name/ward corroborate a candidate; original award file, precise work limits and maintenance terms are not established.'},project['source_id'],'PENDING_REVIEW')],preserve_reviewed_matches=True)
        candidates += 1
    return {'indexed_award_observations':len(records)//4,'reviewed_road_candidates':candidates,'original_archive_status':'UNAVAILABLE'}
