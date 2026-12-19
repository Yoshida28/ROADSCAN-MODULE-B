'use strict';
const $ = id => document.getElementById(id);
const canvas = $('map'), ctx = canvas.getContext('2d');
const cosLat = Math.cos(13.05 * Math.PI / 180);
let roads = [], officialRoads = [], osmRoads = null, zones = [], selected = null, view = {x:80.25*cosLat,y:13.05,zoom:1000}, home, frame, drag, detailRequest = 0;
let viewportWidth=canvas.clientWidth, viewportHeight=canvas.clientHeight, grid=new Map();
const cell=.015;
function setRoads(dataset){
  roads=dataset;grid=new Map();
  for(const road of roads){const [w,s,e,n]=road.box;
    for(let x=Math.floor(w/cell);x<=Math.floor(e/cell);x++)for(let y=Math.floor(s/cell);y<=Math.floor(n/cell);y++){
      const key=`${x}:${y}`;if(!grid.has(key))grid.set(key,[]);grid.get(key).push(road);
    }
  }
}
function visibleRoads(){
  const w=(view.x-(viewportWidth/2+10)/view.zoom)/cosLat,e=(view.x+(viewportWidth/2+10)/view.zoom)/cosLat;
  const s=view.y-(viewportHeight/2+10)/view.zoom,n=view.y+(viewportHeight/2+10)/view.zoom;
  const x0=Math.floor(w/cell),x1=Math.floor(e/cell),y0=Math.floor(s/cell),y1=Math.floor(n/cell);
  if((x1-x0+1)*(y1-y0+1)>=grid.size)return roads;
  const result=new Set();for(let x=x0;x<=x1;x++)for(let y=y0;y<=y1;y++)for(const r of grid.get(`${x}:${y}`)||[])result.add(r);
  return result;
}
const colors = {gcc:'#43a892', other:'#edb55e', unknown:'#7d8c92'};
const format = value => value == null || value === '' ? 'Unknown' : String(value);
function point(coord) {return [(coord[0]*cosLat-view.x)*view.zoom+viewportWidth/2,(view.y-coord[1])*view.zoom+viewportHeight/2];}
function redraw() {if(!frame) frame=requestAnimationFrame(draw);}
function draw() {
  frame=null; const w=viewportWidth=canvas.clientWidth,h=viewportHeight=canvas.clientHeight, dpr=Math.min(devicePixelRatio||1,2);
  if(canvas.width!==Math.round(w*dpr)||canvas.height!==Math.round(h*dpr)){canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);}
  ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);ctx.lineCap='round';ctx.lineJoin='round';
  ctx.beginPath();ctx.strokeStyle='#4b656c';ctx.lineWidth=1;
  for(const zone of zones)trace(zone);ctx.stroke();
  const visible=visibleRoads();
  for(const type of ['unknown','gcc','other']){
    ctx.beginPath();ctx.strokeStyle=colors[type];ctx.lineWidth=view.zoom>15000?1.5:.7;
    for(const r of visible){if(r.type!==type)continue;const a=point([r.box[0],r.box[3]]),b=point([r.box[2],r.box[1]]);if(b[0]<-4||a[0]>w+4||b[1]<-4||a[1]>h+4)continue;trace(r);}
    ctx.stroke();
  }
  if(view.zoom<10000){ctx.font='10px system-ui';ctx.textAlign='center';ctx.fillStyle='#b1c7ca';for(const zone of zones){const [x,y]=point([(zone.box[0]+zone.box[2])/2,(zone.box[1]+zone.box[3])/2]);ctx.strokeStyle='#0c191e';ctx.lineWidth=3;ctx.strokeText(zone.name,x,y);ctx.fillText(zone.name,x,y);}}
  if(selected){ctx.beginPath();ctx.strokeStyle='#f9f0a7';ctx.lineWidth=4;trace(selected);ctx.stroke();}
  $('scale').textContent=`${Math.round(100/view.zoom*111000)} m / 100 px`;
}
function trace(r){for(const line of r.geometry){for(let i=0;i<line.length;i++){const [x,y]=point(line[i]);if(i===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);}}}
function box(lines){let west=Infinity,south=Infinity,east=-Infinity,north=-Infinity;for(const line of lines)for(const [x,y] of line){west=Math.min(west,x);south=Math.min(south,y);east=Math.max(east,x);north=Math.max(north,y);}return [west,south,east,north];}
function fit(bounds, minZoom=0){const [w,s,e,n]=bounds;view={x:(w+e)/2*cosLat,y:(s+n)/2,zoom:Math.min(100000,Math.max(minZoom,Math.min(canvas.clientWidth/Math.max(.0002,(e-w)*cosLat),canvas.clientHeight/Math.max(.0002,n-s))*.82))};redraw();}
function zoom(factor,x=canvas.clientWidth/2,y=canvas.clientHeight/2){const before=view.zoom;view.zoom=Math.max(500,Math.min(150000,before*factor));view.x+=(x-canvas.clientWidth/2)*(1/before-1/view.zoom);view.y-=(y-canvas.clientHeight/2)*(1/before-1/view.zoom);redraw();}
canvas.addEventListener('wheel',e=>{e.preventDefault();const r=canvas.getBoundingClientRect();zoom(Math.exp(-e.deltaY*.001),e.clientX-r.left,e.clientY-r.top);},{passive:false});
canvas.addEventListener('pointerdown',e=>{canvas.setPointerCapture(e.pointerId);drag={x:e.clientX,y:e.clientY,sx:e.clientX,sy:e.clientY};});
canvas.addEventListener('pointermove',e=>{if(!drag)return;view.x-=(e.clientX-drag.x)/view.zoom;view.y+=(e.clientY-drag.y)/view.zoom;drag.x=e.clientX;drag.y=e.clientY;redraw();});
canvas.addEventListener('pointerup',e=>{if(!drag)return;const moved=Math.hypot(e.clientX-drag.sx,e.clientY-drag.sy);drag=null;if(moved<5){const r=canvas.getBoundingClientRect();pick(e.clientX-r.left,e.clientY-r.top);}});
canvas.addEventListener('pointercancel',()=>drag=null);
function pick(x,y){let best=8,hit=null;for(const r of visibleRoads()){const a=point([r.box[0],r.box[3]]),b=point([r.box[2],r.box[1]]);if(x<a[0]-best||x>b[0]+best||y<a[1]-best||y>b[1]+best)continue;for(const line of r.geometry)for(let i=1;i<line.length;i++){const [ax,ay]=point(line[i-1]),[bx,by]=point(line[i]);const dx=bx-ax,dy=by-ay,t=Math.max(0,Math.min(1,((x-ax)*dx+(y-ay)*dy)/(dx*dx+dy*dy||1)));const d=Math.hypot(x-ax-t*dx,y-ay-t*dy);if(d<best){best=d;hit=r;}}}if(hit)select(hit);}
function node(tag,text,parent){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(parent)parent.append(e);return e;}
function field(parent,title,value){node('dt',title,parent);node('dd',format(value),parent);}
function group(parent,title,records){
  node('h3',`${title} (${records.length})`,parent);
  if(!records.length){node('p','No linked record in this registry.',parent);return;}
  for(const r of records){
    const d=node('details',undefined,parent);
    node('summary',`${r.payload.name||r.payload.title||r.payload.match_type||r.id} · ${r.status}`,d);
    d.addEventListener('toggle',()=>{if(d.open&&!d.querySelector('pre'))node('pre',JSON.stringify({...r.payload,record_id:r.id,source_id:r.source_id,last_updated:r.updated},null,2),d);});
  }
}
function sourceList(root,sources){node('h3',`Sources (${sources.length})`,root);for(const s of sources){const el=node('details',undefined,root);node('summary',`${s.organization} — ${s.filename}`,el);if(/^https?:\/\//i.test(s.url)){const a=node('a','Official source',el);a.href=s.url;a.target='_blank';a.rel='noopener noreferrer';}const a=node('a',s.organization.startsWith('ROADSCAN reviewed')?' Download reviewed observation':' Download preserved original',el);a.href=`/api/documents/${encodeURIComponent(s.id)}/download`;node('pre',JSON.stringify(s,null,2),el);}}
function showOSM(d){
  const root=$('details');root.replaceChildren();node('p','OpenStreetMap reference geometry. The official records below show the available authority and ownership evidence. Cross-reference status indicates whether the link is verified.',root);
  for(const r of d.official_segments){const card=node('section',undefined,root);card.className='info-card';node('h4',r.name||r.id,card);const list=node('dl',undefined,card);field(list,'Cross-reference status',r.match_status);field(list,'Official road authority',r.maintenance_authority);field(list,'Official road ownership / vesting',r.ownership_authority);field(list,'Ownership evidence',r.ownership_status);const b=node('button','View official road details',card);b.addEventListener('click',()=>{const target=officialRoads.find(x=>x.id===r.id);if(target){$('layer').value='segments';setRoads(officialRoads);$('coverage').textContent=`${roads.length.toLocaleString()} road segments · ${roads.filter(x=>x.type!=='unknown').length.toLocaleString()} verified authority`;select(target,true);}});}
  group(root,'OSM way',[d.way]);group(root,'Official road cross-reference candidates',d.matches);sourceList(root,d.sources);
}
function dateFields(list,p,keys){
  for(const [key,label] of keys)if(p[key]!=null&&p[key]!=='')field(list,label,p[key]);
}
function show(d){
  const root=$('details');root.replaceChildren();const p=d.segment.payload;
  const lookup=id=>d.authorities.find(r=>r.id===id);
  const authority=lookup(p.maintenance_authority_id), owner=lookup(p.ownership_authority_id);
  const verifiedAuthority=authority?.status==='VERIFIED'&&p.authority_status==='VERIFIED';
  const header=node('section',undefined,root);header.className='info-card';
  node('h3','Road authority & ownership',header);
  const main=node('dl',undefined,header);
  field(main,'Maintenance authority',authority?.payload.name||lookup(p.candidate_maintenance_authority_id)?.payload.name||'Unverified');
  field(main,'Authority evidence',verifiedAuthority?'Verified maintenance authority':p.candidate_maintenance_authority_id?'Candidate — verification pending':'No verified authority record');
  field(main,'Road ownership / vesting',owner?.payload.name||(p.ownership_classification==='PRIVATE'?'Private road — owner name unavailable':'Ownership evidence unavailable'));
  field(main,'Ownership evidence',p.ownership_status==='CORROBORATED_STATUTORY_VESTING'?'Statutory municipal vesting corroborated; individual title unverified':p.ownership_status==='CORROBORATED_GOVERNMENT_HIGHWAY'?'Gazetted government highway corroborated; individual title unverified':p.ownership_status|| (owner?'Documented authority / corridor scope':p.ownership_classification==='PRIVATE'?'Official private-road classification':'Unverified'));
  if(p.ownership_basis){const evidence=node('details',undefined,header);node('summary','Ownership evidence and limitations',evidence);node('p',p.ownership_basis,evidence);}
  if(p.public_maintenance_duty){node('h3','Public maintenance duty',header);node('p',p.public_maintenance_duty,header);}
  else if(verifiedAuthority)node('p','The verified maintenance authority is the documented public contact for this road.',header);
  node('h3','Contractors, contracts & maintenance',root);
  if(!d.contractors.length)node('p','No contractor award or execution record is linked to this road segment in the available official documents.',root);
  for(const project of d.projects){
    const card=node('section',undefined,root);card.className='info-card';node('h4',project.payload.name||project.id,card);
    const scoped=project.status==='VERIFIED'&&(project.payload.segment_ids||[]).includes(d.segment.id);
    const assignment=d.assignments.filter(r=>r.payload.project_id===project.id&&r.status==='VERIFIED');
    node('p',assignment.length?'Verified segment assignment':scoped?'Documented project scope for this segment':'Candidate road/project link — exact coverage unverified',card).className='badge';
    const projectDates=node('dl',undefined,card);
    dateFields(projectDates,project.payload,[['estimate_date','Estimate date'],['actual_start_date','Published work commencement'],['scheduled_completion_date','Expected completion'],['actual_completion_date','Published work completion']]);
    if(project.payload.published_detail_status)field(projectDates,'Project detail evidence','Verified GCC publication');
    if(project.payload.source_archive_status==='INDEXED_OFFICIAL_DOCUMENT_ORIGINAL_DOWNLOAD_UNAVAILABLE')node('p','Official award observation reviewed online; original file retrieval pending.',card);
    const linked=r=>r.payload.project_id===project.id||(r.payload.project_ids||[]).includes(project.id)||r.id===project.id;
    const contracts=d.contracts.filter(linked),awards=d.awards.filter(r=>linked(r)||contracts.some(c=>r.payload.contract_id===c.id));
    const parties=new Set([...awards,...contracts,...assignment].map(r=>r.payload.contractor_id).filter(Boolean));
    for(const id of parties){const party=d.contractors.find(r=>r.id===id);const a=awards.filter(r=>r.payload.contractor_id===id),c=contracts.filter(r=>r.payload.contractor_id===id);const l=node('dl',undefined,card);
      field(l,'Contractor',party?.payload.name||id);field(l,'Identity evidence',party?.status);field(l,'Award / execution role',a.map(r=>`${r.payload.role||'Unknown'} (${r.status})`).join(', ')||'No linked award');
      for(const r of a){dateFields(l,r.payload,[['award_date','Award / LoA date'],['approval_date','Approval date'],['resolution_date','Council resolution date']]);field(l,'Award value (INR)',r.payload.accepted_value_inr);}
      for(const r of c){field(l,'Contract record',r.id);field(l,'Contract evidence',r.status);field(l,'Construction / work duration',r.payload.work_period_days_as_published!=null?`${r.payload.work_period_days_as_published} days`:r.payload.work_period_months!=null?`${r.payload.work_period_months} months`:'Not documented');field(l,'Agreement signed',r.payload.agreement_signed_date);field(l,'Contract commencement',r.payload.actual_start_date||r.payload.actual_maintenance_commencement||r.payload.concession_start||r.payload.appointed_date_as_reported);field(l,'Contract / maintenance expiry',r.payload.scheduled_concession_end||r.payload.actual_maintenance_expiry||r.payload.maintenance_end_date);dateFields(l,r.payload,[['loa_date','LoA date'],['routine_maintenance_handover','Routine maintenance begins'],['major_maintenance_handover','Major maintenance handover'],['scheduled_completion_date','Scheduled completion'],['actual_completion_date','Actual completion'],['maintenance_start_date','Maintenance start'],['dlp_start_date','DLP start'],['dlp_expiry_date','DLP expiry'],['scheduled_handover','Scheduled handover']]);field(l,'Maintenance evidence',r.payload.maintenance_status);}
      if(!c.length)field(l,'Signed contract / operative dates','Not available in linked records');
      let obligations=d.obligations.filter(r=>r.payload.contractor_id===id&&(linked(r)||c.some(k=>r.payload.contract_id===k.id)));
      if(!obligations.length)obligations=assignment.filter(r=>r.payload.contractor_id===id).flatMap(r=>(r.payload.obligations||[]).map(o=>({status:o.verification_status||r.status,payload:o})));
      if(!obligations.length)node('p','Applicable contractor maintenance clauses have not been verified.',card);
      for(const o of obligations){const q=o.payload;node('h4',(q.type||'Maintenance obligation').replaceAll('_',' '),card);const fields=node('dl',undefined,card);field(fields,'Evidence status',o.status);field(fields,'Effective start',q.start||q.appointed_date_as_reported);field(fields,'Effective end',q.end||q.contractual_expiry_date);field(fields,'Scheduled handover',q.scheduled_handover);field(fields,'Defect categories',q.defect_categories?.join(', '));if(q.description)node('p',q.description,card);if(q.verification_scope)node('p',q.verification_scope,card);}
    }
    if(!parties.size)node('p','No documented contractor for this project in the available records.',card);
  }
  node('h3','Road information',root);const list=node('dl',undefined,root);field(list,'Segment ID',d.segment.id);field(list,'Road ID',p.road_id);field(list,'Geometry status',d.segment.status);field(list,'Zone',p.zone);field(list,'Ward',p.ward);field(list,'Class',p.classification);field(list,'Length (published m)',p.length_m);
  const raw=node('details',undefined,root);node('summary','Full registry and cross-reference records',raw);
  group(raw,'Road inventory',[d.road].filter(Boolean));group(raw,'Authorities',d.authorities);group(raw,'Projects',d.projects);group(raw,'Assignments',d.assignments);group(raw,'Contracts',d.contracts);group(raw,'Awards / selections',d.awards);group(raw,'Contractors',d.contractors);group(raw,'Documented obligations',d.obligations);group(raw,'Tenders',d.tenders);group(raw,'Cross-reference evidence',d.matches);group(raw,'OSM ways',d.osm_ways);sourceList(root,d.sources);
}
async function select(r,center=false){selected=r;redraw();if(center)fit(r.box,12000);$('results').hidden=true;$('road-title').textContent=r.name;$('hint').textContent=`Zone ${format(r.zone)} · Ward ${format(r.ward)}`;$('details').textContent='Loading evidence…';const token=++detailRequest;try{const response=await fetch(`/api/map/${r.isOSM?'osm':'segments'}/${encodeURIComponent(r.id)}`);if(!response.ok)throw Error('Could not retrieve road evidence');const data=await response.json();if(token===detailRequest){
  const geometry=(r.isOSM?data.way:data.segment)?.payload.geometry;
  if(geometry){const coords=geometry.coordinates||geometry;selected={...r,geometry:typeof coords[0][0]==='number'?[coords]:coords};redraw();}
  (r.isOSM?showOSM:show)(data);
}}catch(e){if(token===detailRequest)$('details').textContent=e.message;}}
$('search').addEventListener('input',()=>{const q=$('search').value.trim().toLowerCase(),root=$('results');root.replaceChildren();root.hidden=!q;if(!q)return;const found=roads.filter(r=>`${r.name} ${r.id} ward ${r.ward} zone ${r.zone}`.toLowerCase().includes(q)).slice(0,50);for(const r of found){const b=node('button',`${r.name} · Ward ${format(r.ward)} · ${r.id}`,root);b.addEventListener('click',()=>select(r,true));}if(!found.length)node('p','No matching road.',root);});
function decodeRoads(data,isOSM=false){return data.map(([id,name,zone,ward,authority,status,geometry])=>({id,name,zone,ward,status,geometry,box:box(geometry),isOSM,type:authority==='gcc'?'gcc':authority?'other':'unknown'}));}
$('layer').addEventListener('change',async()=>{const layer=$('layer');layer.disabled=true;selected=null;++detailRequest;$('details').replaceChildren();$('road-title').textContent='Select a road';$('hint').textContent='Click a road on the map or search by name.';$('search').value='';$('results').hidden=true;try{if(layer.value==='osm'){if(!osmRoads){$('coverage').textContent='Loading OSM reference…';const response=await fetch('/api/map/osm?simplified=1');if(!response.ok)throw Error('OSM reference unavailable');osmRoads=decodeRoads(await response.json(),true);}setRoads(osmRoads);$('coverage').textContent=`${roads.length.toLocaleString()} OSM ways · Authority requires official cross-reference`;}else{setRoads(officialRoads);$('coverage').textContent=`${roads.length.toLocaleString()} road segments · ${roads.filter(r=>r.type!=='unknown').length.toLocaleString()} verified authority`;}redraw();}catch(e){layer.value='segments';setRoads(officialRoads);$('coverage').textContent=e.message;redraw();}finally{layer.disabled=false;}});
$('reset').addEventListener('click',()=>{if(home)fit(home);});$('in').addEventListener('click',()=>zoom(1.6));$('out').addEventListener('click',()=>zoom(1/1.6));new ResizeObserver(redraw).observe(canvas);
(async()=>{try{const [response,zoneResponse]=await Promise.all([fetch('/api/map/segments?simplified=1'),fetch('/api/map/zones')]);if(zoneResponse.ok){zones=(await zoneResponse.json()).filter(z=>z.geometry).map(z=>{const geometry=z.geometry.type==='MultiPolygon'?z.geometry.coordinates.flat():z.geometry.coordinates;return {name:z.name||z.zone,geometry,box:box(geometry)};});}if(!response.ok)throw Error('Road inventory unavailable');const data=await response.json();officialRoads=decodeRoads(data);setRoads(officialRoads);if(!roads.length){$('coverage').textContent='No road inventory imported';return;}home=box(roads.map(r=>[[r.box[0],r.box[1]],[r.box[2],r.box[3]]]));fit(home);$('coverage').textContent=`${roads.length.toLocaleString()} road segments · ${roads.filter(r=>r.type!=='unknown').length.toLocaleString()} verified authority`; }catch(e){$('coverage').textContent=e.message;}})();
