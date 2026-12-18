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
