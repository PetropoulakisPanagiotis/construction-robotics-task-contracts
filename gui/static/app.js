'use strict';
const state = {docs: [], selected: null, sequence: 0, tab: 'editor', editor: 'text', validation: null, displayedReport: null, reportHistory: [], rememberReports: false, candidate: null, metadata: null, templates: [], fileType: 'all', sidebarSource: 'workspace', expandedFolders: new Set(), registryRecords: [], localRegistry: false, configurationEntries: [], configuration: null};
const $ = (id) => document.getElementById(id);
const TYPES = {task:'TS',feedback:'FB',verification_policy:'VP',verification_rule:'VR',command:'CM',robot_profile:'RP',robot_state:'RS',capabilities:'CP',operating_context:'OC',semantic_zones:'ZN',environment_resource:'EN',spatial_registration:'SR',issue_policies:'IP',observation:'OB',review:'RV',resolution_selection:'PS',resolution_rules:'RR'};
function element(tag, cls, content) { const node = document.createElement(tag); if (cls) node.className = cls; if (content !== undefined) node.textContent = String(content); return node; }
function showNotice(message, type='') {const node=$('notice');node.textContent=message;node.className='notice'+(type?' '+type:'');}
function setBusy(node, busy, message) {node.disabled=busy;if(message) node.dataset.label=node.dataset.label||node.textContent;node.textContent=busy?'Working…':(node.dataset.label||node.textContent);}
let hostedProcessingApproved = false;
function allowHostedProcessing(){
  if(state.metadata?.hosted_mode===false || (!state.metadata && ['localhost','127.0.0.1'].includes(location.hostname)) || hostedProcessingApproved)return true;
  const approved=confirm('Hosted research demo: documents and edited values will be sent to the Python service for processing. Do not submit confidential, personal, or unpublished project information. This service is not private storage. Continue?');
  if(approved)hostedProcessingApproved=true;
  return approved;
}
// Serialize this browser's requests to avoid competing with background reference checks.
let apiQueue = Promise.resolve();
let validationController = null;
class ApiError extends Error {
  constructor(code, message) {super(message);this.name='ApiError';this.code=code;}
}
function apiError(err) {return err.code ? `${err.code}: ${err.message}` : err.message;}
async function api(path, data, options={}) {
  if(!allowHostedProcessing())throw new ApiError('CANCELLED','Request cancelled; no document data sent.');
  const send=async()=>{
    if(options.signal?.aborted || (options.current && !options.current()))throw new DOMException('Request cancelled','AbortError');
    const response=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
    let packet;
    try{packet=await response.json();}
    catch{throw new ApiError(response.status===429?'SERVER_BUSY':'SERVER_ERROR',
      response.status===429?'Workbench is busy; retry shortly':'Server returned an invalid response');}
    if(!response.ok||packet.ok===false)throw new ApiError(packet.code||(response.status===429?'SERVER_BUSY':'REQUEST_FAILED'),packet.error||'Request failed');
    return packet.result;
  };
  const request=apiQueue.then(send,send);
  apiQueue=request.catch(()=>{});
  if(!options.signal)return request;
  // Cancel waiting immediately, but retain the underlying server request in the queue.
  return new Promise((resolve,reject)=>{
    const abort=()=>{options.signal.removeEventListener('abort',abort);reject(new DOMException('Request cancelled','AbortError'));};
    if(options.signal.aborted){abort();return;}
    options.signal.addEventListener('abort',abort,{once:true});
    request.then(value=>{options.signal.removeEventListener('abort',abort);resolve(value);},
                 err=>{options.signal.removeEventListener('abort',abort);reject(err);});
  });
}
function allDocuments(){return state.docs.map(({id,path,kind,text})=>({id,path,kind,text}));}
function current(){return state.docs.find(d=>d.id===state.selected)||null;}
function describe(doc){try{const o=JSON.parse(doc.text);if(o&&typeof o==='object'&&!Array.isArray(o))return [o.task_id,o.policy_id,o.verification_rule_id,o.robot_id,o.event_id,o.environment_id].find(x=>typeof x==='string')||doc.kind;}catch{}return doc.kind;}
function addDocs(list){invalidateResults();let first=null;for(const d of list){if(typeof d.text!=='string')continue;const id='doc-'+(++state.sequence);state.docs.push({id,path:d.path||'imported.json',kind:d.kind||'auto',text:d.text,dirty:false});if(!first)first=id;}if(first)selectDoc(first);renderLists();return list.length;}
function selectDoc(id){const doc=state.docs.find(d=>d.id===id);if(!doc)return;state.selected=id;state.candidate=null;$('selected-path').textContent=doc.path;$('editor-caption').textContent=describe(doc)+' · Editable local JSON instance';$('kind').value=doc.kind;$('json-text').value=doc.text;updateParseState();renderLists();if(state.editor==='fields')openFieldEditor().catch(err=>showNotice(err.message,'error'));if(typeof dependencySelectDocument==='function')dependencySelectDocument(id);}
function fileFormat(doc){return /\.ya?ml$/i.test(doc.path)?'yaml':'json';}
function renderLists(){
  const query=$('filter-files').value.trim().toLowerCase();
  const list=$('file-list');list.replaceChildren();
  const tree={folders:new Map(),docs:[]};
  for(const doc of state.docs){
    if(state.fileType!=='all'&&fileFormat(doc)!==state.fileType)continue;
    if(query&&!`${doc.path} ${doc.kind} ${describe(doc)}`.toLowerCase().includes(query))continue;
    let node=tree;const parts=doc.path.replace(/\\/g,'/').split('/').filter(Boolean);
    for(const part of parts.slice(0,-1)){
      if(!node.folders.has(part))node.folders.set(part,{folders:new Map(),docs:[]});
      node=node.folders.get(part);
    }
    node.docs.push(doc);
  }
  function paint(node,parent,prefix=''){
    for(const [name,children] of [...node.folders].sort((a,b)=>a[0].localeCompare(b[0]))){
      const path=prefix?`${prefix}/${name}`:name;
      const folder=element('details','workspace-folder');
      folder.open=!state.expandedFolders.has('closed:'+path);
      folder.append(element('summary','',`▸ ${name}`));
      folder.addEventListener('toggle',()=>{
        if(folder.open)state.expandedFolders.delete('closed:'+path);
        else state.expandedFolders.add('closed:'+path);
      });
      const contents=element('div','workspace-children');paint(children,contents,path);folder.append(contents);parent.append(folder);
    }
    for(const d of node.docs.sort((a,b)=>a.path.localeCompare(b.path))){
      const button=element('button','file-item'+(state.selected===d.id?' active':''));
      button.type='button';button.draggable=true;
      button.ondragstart=e=>{if(typeof depStartDrag==='function')depStartDrag(e,d.id);};
      button.setAttribute('aria-current',state.selected===d.id?'true':'false');
      const short=element('span','file-type',fileFormat(d)==='yaml'?'YML':(TYPES[d.kind]||'{}'));
      const details=element('span');details.style.minWidth='0';details.style.flex='1';
      details.append(element('span','name',d.path.replace(/\\/g,'/').split('/').at(-1)+(d.dirty?' •':'')),
        element('span','detail',`${d.kind} · ${fileFormat(d)==='yaml'?'YAML imported as JSON':describe(d)}`));
      button.append(short,details);button.onclick=()=>{selectDoc(d.id);switchTab('editor');};parent.append(button);
    }
  }
  paint(tree,list);$('document-count').textContent=state.docs.length;
  renderAssets();refreshSelectors();
}
function renderAssets(){
  const list=$('asset-list');list.replaceChildren();let count=0;
  for(const doc of state.docs.filter(d=>d.kind==='environment_resource')){
    let resource;try{resource=JSON.parse(doc.text);}catch{continue;}
    const assets=resource?.assets;
    if(!assets||typeof assets!=='object'||Array.isArray(assets))continue;
    for(const [name,asset] of Object.entries(assets)){
      if(!asset||typeof asset!=='object')continue;
      count++;
      const row=element('button','asset-entry');row.type='button';
      row.append(element('strong','',name),element('span','',String(asset.uri||'URI missing')));
      row.title=`Open environment resource ${doc.path}`;
      row.onclick=()=>{selectDoc(doc.id);showSidebarSource('workspace');switchTab('editor');};list.append(row);
    }
  }
  $('asset-count').textContent=count;
  if(!count)list.append(element('p','sidebar-hint','No environment_resource assets declared in the workspace.'));
}
function showSidebarSource(source){
  state.sidebarSource=source;
  for(const view of ['workspace','registry','assets','resolution-config','checks-config']){
    $('sidebar-'+view).hidden=view!==source;
    document.querySelector(`[data-source="${view}"]`).classList.toggle('active',view===source);
  }
  if(source==='registry')refreshRegistry();
  if(source==='assets')renderAssets();
  if(source==='resolution-config'||source==='checks-config')refreshConfigurations();
}
async function registryGet(path){
  const response=await fetch('/api/registry'+path);
  const packet=await response.json();
  if(!response.ok||!packet.ok)throw new Error(packet.error||'Registry unavailable');
  return packet.result;
}
async function refreshRegistry(){
  try{
    const data=await registryGet('');
    state.registryRecords=data.entries;state.localRegistry=data.local_enabled;
    $('registry-mode').textContent=data.local_enabled?
      `Samples (read-only) + local registry: ${data.local_root}`:data.sample_label;
    $('register-selected').hidden=!data.local_enabled;
    renderRegistry();
  }catch(err){$('registry-list').replaceChildren(element('p','sidebar-hint',err.message));}
}
function registryQuery(entry){
  return '?'+new URLSearchParams({source:entry.source,kind:entry.kind,identity:entry.identity,revision:entry.revision});
}
async function openRegistryRevision(entry,exportOnly=false){
  try{
    const result=await registryGet('/revision'+registryQuery(entry));
    const text=JSON.stringify(result.document,null,2)+'\n';
    if(exportOnly){download(`${entry.kind}-${entry.identity}-${entry.revision}.json`,text);return;}
    const path=`registry/${entry.kind}/${entry.identity}/${entry.revision}.json`;
    addDocs([{path,kind:entry.kind,text}]);showSidebarSource('workspace');switchTab('editor');
    showNotice(`Opened ${entry.source} registry revision as an editable draft. Its stored version is unchanged.`,'success');
  }catch(err){showNotice('Cannot open registry revision: '+err.message,'error');}
}
function renderRegistry(){
  const list=$('registry-list');list.replaceChildren();
  const query=$('filter-registry').value.trim().toLowerCase();
  const entries=state.registryRecords.filter(e=>!query||
    `${e.source} ${e.kind} ${e.identity} ${e.revision}`.toLowerCase().includes(query));
  const groups=new Map();
  for(const entry of entries){
    const key=`${entry.source} / ${entry.kind}`;
    if(!groups.has(key))groups.set(key,[]);groups.get(key).push(entry);
  }
  for(const [key,group] of groups){
    const folder=element('details','registry-folder');folder.open=true;
    folder.append(element('summary','',`${key} (${group.length})`));
    for(const entry of group){
      const row=element('div','registry-record');
      row.append(element('span','registry-identity',`${entry.identity} · ${entry.revision}`));
      const actions=element('div','registry-buttons');
      const open=element('button','','Open draft');open.onclick=()=>openRegistryRevision(entry);
      const exportButton=element('button','','Export');exportButton.onclick=()=>openRegistryRevision(entry,true);
      actions.append(open,exportButton);row.append(actions);folder.append(row);
    }
    list.append(folder);
  }
  if(!entries.length)list.append(element('p','sidebar-hint','No matching registered revisions. Import a draft or configure a local registry root.'));
}
async function registerSelectedRevision(){
  const doc=current();if(!doc){showNotice('Select a workspace document to register.','error');return;}
  if(!state.localRegistry){showNotice('Registration is available only with a configured local registry.','error');return;}
  if(!confirm(`Register ${doc.path} as a new immutable offline revision? This cannot overwrite an existing revision. L1/L2 checks will run first; this does not activate or authorize a robot.`))return;
  const button=$('register-selected');setBusy(button,true);
  try{
    const result=await api('registry/register',{documents:allDocuments(),file_id:doc.id});
    showNotice(`Registered ${result.contract_type}/${result.identity}/${result.revision} (offline only).`,'success');
    await refreshRegistry();
  }catch(err){showNotice('Registration blocked: '+apiError(err),'error');}
  finally{setBusy(button,false);}
}
function fillSelect(node, docs, label, selected){const last=selected||node.value;node.replaceChildren();const empty=element('option','',label);empty.value='';node.append(empty);for(const d of docs){const opt=element('option','',`${d.path.split('/').at(-1)} · ${describe(d)}`);opt.value=d.id;node.append(opt);}node.value=docs.some(d=>d.id===last)?last:(docs.some(d=>d.id===state.selected)?state.selected:'');}
function refreshSelectors(){fillSelect($('resolve-doc'),state.docs.filter(d=>state.metadata?.schema_by_kind?.[d.kind]||d.kind==='robot_state'),'Select contract', $('resolve-doc').value);fillSelect($('task-doc'),state.docs.filter(d=>d.kind==='task'),'Select task revision', $('task-doc').value);fillSelect($('command-doc'),state.docs.filter(d=>d.kind==='command'),'Select command', $('command-doc').value);fillSelect($('command-state-doc'),state.docs.filter(d=>d.kind==='robot_state'),'No snapshot supplied', $('command-state-doc').value);refreshFeedbackSummary();}
function refreshFeedbackSummary(){const target=state.docs.find(d=>d.id===$('task-doc').value);if(!target){$('feedback-summary').textContent='No task selected';return}let obj;try{obj=JSON.parse(target.text)}catch{$('feedback-summary').textContent='Task JSON is invalid';return}const related=state.docs.filter(d=>{if(d.kind!=='feedback')return false;try{const f=JSON.parse(d.text);return f.task_id===obj.task_id&&f.task_revision===obj.task_revision;}catch{return false}});$('feedback-summary').textContent=`${related.length} matching feedback event(s) uploaded · trust not established`;}
function updateParseState(){const d=current();const status=$('parse-state');if(!d){status.textContent='No document selected';status.className='';return;}try{JSON.parse(d.text);status.textContent='JSON syntax OK (browser only); schema and strict checks not yet run';status.className='valid';}catch(err){status.textContent='JSON_PARSE_ERROR: '+err.message;status.className='invalid';}}
function invalidateResults(){if(typeof dependencyInvalidate==='function')dependencyInvalidate();state.validation=null;state.displayedReport=null;$('save-report').disabled=true;state.candidate=null;$('validation-report').className='result-empty';$('validation-report').textContent='Documents changed. Run validation again.';$('resolve-report').className='result-empty';$('resolve-report').textContent='Documents changed. Run resolution again.';$('completion-report').className='result-empty';$('completion-report').textContent='Documents changed. Run completion evaluation again.';}
function updateCurrentText(text){const d=current();if(!d)return;if(d.text!==text)d.dirty=true;d.text=text;$('json-text').value=text;updateParseState();invalidateResults();renderLists();}
function switchTab(name){state.tab=name;for(const button of document.querySelectorAll('.tabs [data-tab]'))button.classList.toggle('active',button.dataset.tab===name);for(const tab of ['editor','resolve','validate','complete','command','config'])$('panel-'+tab).classList.toggle('active',tab===name);$('download-doc').textContent=name==='config'?'Save YAML…':'Save JSON…';}
function makeBadge(str){return element('span','pill '+str,str);}
function card(title, badge){const box=element('article','result-card');const head=element('div','card-heading');head.append(element('h3','',title));if(badge)head.append(makeBadge(badge));box.append(head);return box;}
function openReportDocument(id){
  const doc=state.docs.find(item=>item.id===id);
  if(!doc){showNotice('This report document is no longer in the workspace. Run validation again.','error');return;}
  // Navigate using the immutable workspace ID, not a potentially duplicated filename.
  setEditorMode('text');selectDoc(id);switchTab('editor');
  document.querySelector('#file-list .file-item.active')?.scrollIntoView({block:'nearest'});
  $('panel-editor').scrollIntoView({behavior:'smooth',block:'start'});
  $('json-text').focus({preventScroll:true});
  showNotice(`Opened ${doc.path} in the JSON editor. This is the in-browser draft, not the file on disk.`);
}
function reportFileLink(id,label){
  const button=element('button','report-file-link',label);
  button.type='button';button.title=`Open ${label} in JSON editor`;
  button.setAttribute('aria-label',button.title);
  button.onclick=()=>openReportDocument(id);
  return button;
}
function lineItem(finding){const line=element('div','finding');line.append(element('span',finding.severity==='ERROR'?'error':'unknown',finding.severity),element('strong','',finding.code),element('div','',finding.message+(finding.path?' · '+finding.path:'')));return line;}
function pre(data){const block=element('pre','report-pre',JSON.stringify(data,null,2));return block;}
function download(name,text,mime='application/json'){const a=document.createElement('a');const blob=new Blob([text],{type:mime});a.href=URL.createObjectURL(blob);a.download=name.replace(/[\\/]/g,'_');a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);}
function safeName(s){return s.split('/').at(-1).replace(/[?#]/g,'_');}
function jsonFilename(doc){return safeName(doc.path).replace(/\.(yaml|yml)$/i,'.json').replace(/\.json$/i,'')+'.json';}
function saveTarget(){return state.tab==='config'?state.configuration:current();}
function saveFilename(target){return state.tab==='config'?safeName(target.path):jsonFilename(target);}
function openSaveDialog(){
  const doc=saveTarget();if(!doc){showNotice('Select a document or YAML configuration first.','error');return;}
  const configuration=state.tab==='config';
  $('save-title').textContent=configuration?'Save YAML configuration':'Save JSON document';
  $('save-name').textContent=doc.path;
  $('overwrite-doc').disabled=!doc.saveHandle || state.metadata?.hosted_mode===true;
  $('overwrite-local-config').hidden=!configuration;
  $('overwrite-local-config').disabled=!configuration||!state.metadata?.local_config_overwrite;
  $('save-hint').textContent=configuration?
    (state.metadata?.hosted_mode?
      'Hosted mode: download only. Overwrite and browser-selected Save As are disabled; no cloud storage is used.':
      state.metadata?.local_config_overwrite?
        'Local mode: use Download, Save As, or explicitly overwrite this exact packaged YAML file. Overwrite is validated and requires a restart.':
        'Package overwrite disabled. Launch locally with --allow-config-overwrite to enable it. You can still download or Save As.'):
    (doc.saveHandle?`Overwrite the file you previously selected: ${doc.saveHandle.name}.`:
      'Imported files cannot be silently overwritten. Save As asks you to choose a file; your browser confirms replacement.');
  $('save-as-doc').disabled=configuration&&state.metadata?.hosted_mode===true;
  $('save-dialog').showModal();
}
async function saveSelected(mode){
  const doc=saveTarget();if(!doc)return;
  const configuration=state.tab==='config';
  const mime=configuration?'application/x-yaml':'application/json';
  const filename=saveFilename(doc);
  if(mode==='download'){
    download(filename,doc.text,mime);$('save-dialog').close();
    showNotice('Download requested. The browser chooses where to put the file; no existing package file was modified.');return;
  }
  if(configuration&&state.metadata?.hosted_mode){
    showNotice('Hosted configuration editor is download-only; no cloud or local overwrite is supported.','error');return;
  }
  if(mode==='package'){
    if(!configuration||!state.metadata?.local_config_overwrite)return;
    if(!confirm(`Overwrite the packaged configuration ${doc.path} on this local server?\nThe backend validates it and requires a service restart. This does not authorize a robot mission.`))return;
    try{
      const saved=await api('configuration/write',{path:doc.path,text:doc.text,expected_sha256:doc.sha256});
      doc.sha256=saved.sha256;doc.original=doc.text;doc.dirty=false;
      updateConfigStatus();$('save-dialog').close();showNotice(saved.message,'success');
    }catch(err){showNotice('Package overwrite rejected: '+apiError(err),'error');}
    return;
  }
  if(typeof window.showSaveFilePicker!=='function'){
    showNotice('Choose Download copy: this browser does not support choosing a writable file location.','error');return;
  }
  try{
    if(mode==='overwrite'&&!doc.saveHandle){showNotice('Use Save As first to select a file.','error');return;}
    if(mode==='overwrite'&&!confirm(`Overwrite ${doc.saveHandle.name} with the current ${configuration?'YAML':'JSON'} draft?`))return;
    const handle=mode==='overwrite'?doc.saveHandle:await window.showSaveFilePicker({
      suggestedName:filename,types:[configuration?
        {description:'YAML configuration',accept:{'application/x-yaml':['.yaml','.yml']}}:
        {description:'JSON document',accept:{'application/json':['.json']}}]});
    const writable=await handle.createWritable();
    await writable.write(doc.text);await writable.close();
    doc.saveHandle=handle;
    if(configuration){showNotice(`Saved a user-selected copy of ${handle.name}; the packaged configuration is unchanged.`,'success');}
    else{
      doc.dirty=false;
      if(mode==='save-as'&&doc.path!==handle.name){doc.path=handle.name;invalidateResults();}
      $('selected-path').textContent=doc.path;renderLists();
      showNotice(`Saved ${handle.name}. The JSON draft is not automatically validated or admitted.`,'success');
    }
    $('save-dialog').close();
  }catch(err){if(err?.name!=='AbortError')showNotice('Save failed: '+err.message,'error');}
}
// Reports are browser-side only: no imported source JSON is persisted or sent to a storage API.
let reportHistoryReady=Promise.resolve();
let reportHistoryWrites=Promise.resolve();
function storedReports(value){
  return new Promise((resolve,reject)=>{
    if(!window.indexedDB){reject(new Error('IndexedDB unavailable'));return;}
    const request=indexedDB.open('backbone-workbench-report-history',1);
    request.onupgradeneeded=()=>request.result.createObjectStore('history');
    request.onerror=()=>reject(request.error);
    request.onsuccess=()=>{
      const db=request.result,tx=db.transaction('history',value===undefined?'readonly':'readwrite');
      const entry=tx.objectStore('history');
      const operation=value===undefined?entry.get('recent'):entry.put(value,'recent');
      operation.onsuccess=()=>{if(value===undefined)resolve(operation.result||[]);};
      tx.oncomplete=()=>{db.close();if(value!==undefined)resolve();};
      tx.onerror=()=>{db.close();reject(tx.error);};
      tx.onabort=()=>{db.close();reject(tx.error);};
    };
  });
}
function persistReportHistory(forceClear=false){
  const records=!forceClear&&state.rememberReports?state.reportHistory.slice(0,5):[];
  reportHistoryWrites=reportHistoryWrites.then(()=>storedReports(records)).catch(()=>{
    $('report-history-hint').textContent='Browser storage unavailable: history will last only until this page is closed.';
  });
  return reportHistoryWrites;
}
function renderReportHistory(){
  $('report-history-count').textContent=state.reportHistory.length;
  $('clear-report-history').disabled=!state.reportHistory.length;
  const list=$('report-history-list');list.replaceChildren();
  for(const entry of state.reportHistory){
    const row=element('div','report-history-entry');
    const label=element('span','',`${new Date(entry.saved_at).toLocaleString()} · ${entry.target||'Workspace'} · `);
    label.append(makeBadge(entry.decision));
    const open=element('button','','Open');open.type='button';open.onclick=()=>openHistoricalReport(entry);
    const remove=element('button','','Remove');remove.type='button';remove.title='Remove this stored report';
    remove.onclick=()=>{state.reportHistory=state.reportHistory.filter(item=>item.id!==entry.id);renderReportHistory();if(state.rememberReports)persistReportHistory();};
    row.append(label,open,remove);list.append(row);
  }
}
function configureReportHistory(hosted){
  let setting=null;
  try{setting=localStorage.getItem('backbone-workbench-remember-reports');}catch{}
  state.rememberReports=setting===null?!hosted:setting==='yes';
  $('remember-reports').checked=state.rememberReports;
  $('report-history-hint').textContent=hosted?
    'Hosted demo: opt in to keep reports on this device. No server storage; findings may contain identifiers.':
    'Only completed reports are kept on this device (max 5). Source JSON is not stored.';
  if(state.rememberReports){
    reportHistoryReady=storedReports().then(saved=>{
      const present=new Set(state.reportHistory.map(entry=>entry.id));
      const valid=Array.isArray(saved)?saved.filter(entry=>entry?.id&&entry.result?.summary&&Array.isArray(entry.result.documents)):[];
      state.reportHistory=[...state.reportHistory,...valid.filter(entry=>!present.has(entry.id))].slice(0,5);
      renderReportHistory();
    }).catch(()=>{$('report-history-hint').textContent='Browser storage unavailable: history is session-only.';});
  }
}
async function reportInputHash(snapshot){
  if(!globalThis.crypto?.subtle)return null;
  const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(snapshot));
  return Array.from(new Uint8Array(digest),byte=>byte.toString(16).padStart(2,'0')).join('');
}
async function captureReport(result,snapshot,selected){
  let fingerprint=null;
  try{fingerprint=await reportInputHash(snapshot);}catch{}
  const summary=result.summary;
  return {id:globalThis.crypto?.randomUUID?.()||`${Date.now()}-${Math.random()}`,saved_at:new Date().toISOString(),
    target:selected?.path||null,inputs:JSON.parse(snapshot).map(({id,path,kind})=>({id,path,kind})),scope:summary.scope,decision:summary.rejected?'REJECTED':summary.review_required?'REVIEW_REQUIRED':'VALID',
    backbone_version:state.metadata?.version||null,input_sha256:fingerprint,result};
}
function keepReport(entry){
  state.displayedReport=entry;$('save-report').disabled=false;
  state.reportHistory=[entry,...state.reportHistory].slice(0,5);renderReportHistory();
  if(state.rememberReports)reportHistoryReady.then(()=>persistReportHistory());
}
function saveReport(){
  const entry=state.displayedReport;if(!entry)return;
  const filename='backbone-validation-'+entry.saved_at.replace(/[:.]/g,'-')+'.json';
  download(filename,JSON.stringify({format:'backbone-validation-report-v1',...entry},null,2)+'\n');
  showNotice('Report download requested. The browser controls where the JSON file is saved.');
}
async function openHistoricalReport(entry){
  if(validationController){showNotice('Cancel current validation before opening history.','error');return;}
  let sameWorkspace=false;
  try{sameWorkspace=Boolean(entry.input_sha256&&entry.input_sha256===await reportInputHash(JSON.stringify(allDocuments())));}catch{}
  state.validation=null;state.displayedReport=entry;$('save-report').disabled=false;
  switchTab('validate');showSummary(entry.result,true,sameWorkspace);
  showNotice('Historical report opened; findings are not revalidated. Run all checks for the current workspace.');
}
function reportReferenceTools(link){
  const box=element('div','reference-repair');
  box.append(element('div','helper',`Expected ${link.target_kind}: ${JSON.stringify(link.identity)} · graph diagnostic, not a validation decision.`));
  if(link.candidates?.length){
    box.append(element('div','helper',`Loaded candidates: ${link.candidates.map(item=>item.path+' ('+JSON.stringify(item.identity)+')').join('; ')}. Check exact revision before use.`));
  }
  const controls=element('div','source-actions');
  const open=element('button','','Open source');open.onclick=()=>openReportDocument(link.source);
  const imp=element('button','','Import target…');imp.onclick=()=>$('files').click();
  const validate=element('button','','Revalidate source');validate.onclick=()=>runValidation(link.source);
  controls.append(open,imp,validate);box.append(controls);return box;
}
function showSummary(result,historical=false,canOpen=true){const parent=$('validation-report');parent.className='';parent.replaceChildren();const data=result.summary;if(historical)parent.append(element('p','history-banner',`HISTORICAL REPORT · ${state.displayedReport.saved_at} · Input SHA-256: ${state.displayedReport.input_sha256||'unavailable'} · This is not current validation.`));const cards=element('div','summary-cards');for(const [label,val] of [['Documents',data.documents],['Valid',data.valid],['Needs review',data.review_required],['Rejected',data.rejected]]){const item=element('div','metric');item.append(element('b','',val),element('span','',label));cards.append(item)}parent.append(cards);
if(result.links?.length){const connections=card('Exact imported-document references',`${result.links.filter(l=>l.status==='RESOLVED').length}/${result.links.length}`);
for(const link of result.links){const source=canOpen?state.docs.find(d=>d.id===link.source):null;const target=canOpen?state.docs.find(d=>d.id===link.target):null;const line=element('div','finding');const detail=element('div');detail.append(document.createTextNode(`${link.relation} → `));detail.append(target?reportFileLink(target.id,target.path):document.createTextNode(historical?(state.displayedReport.inputs?.find(d=>d.id===link.target)?.path||link.target||'not loaded'):'not loaded/ambiguous'));line.append(makeBadge(link.status),source?reportFileLink(source.id,source.path):element('strong','',result.documents.find(d=>d.id===link.source)?.path||link.source||'?'),detail);if(canOpen&&(link.status==='MISSING'||link.status==='AMBIGUOUS'))line.append(reportReferenceTools(link));connections.append(line)}parent.append(connections)}
for(const item of result.documents){const box=card(item.path+' · '+item.kind,item.report.decision);const heading=box.querySelector('.card-heading h3');heading.replaceChildren(canOpen?reportFileLink(item.id,item.path+' · '+item.kind):document.createTextNode(item.path+' · '+item.kind));const fs=item.report.findings;if(fs.length===0)box.append(element('p','muted','No findings within the supplied validation scope.'));else for(const f of fs.slice(0,60))box.append(lineItem(f));if(fs.length>60)box.append(element('p','muted',`… ${fs.length-60} additional findings not shown`));parent.append(box);}if(data.scope==='OFFLINE_SELECTED_DOCUMENT_NOT_RUNTIME_ADMISSION')parent.append(element('p','helper','Selected document only: other loaded files provided reference context but were not independently validated. Use Run all checks for workspace-wide validation.'));parent.append(element('p','helper',`Scope: ${data.scope}. A VALID document is not proof that a robot can safely execute a task.`));}
async function runValidation(fileId=null){
  if(validationController)return;
  const selected=fileId?state.docs.find(d=>d.id===fileId):null;
  if(fileId&&!selected){showNotice('Select a document to validate.','error');return;}
  const documents=allDocuments(),snapshot=JSON.stringify(documents);
  const controller=new AbortController();validationController=controller;
  const button=$(fileId?'validate-selected':'run-validate');
  const other=$(fileId?'run-validate':'validate-selected');
  setBusy(button,true,fileId?'Validate selected (L1 + L2)':'Run all checks');other.disabled=true;
  state.displayedReport=null;$('save-report').disabled=true;
  $('cancel-validate').hidden=false;switchTab('validate');
  $('validation-report').className='result-empty';
  $('validation-report').textContent=fileId?`RUNNING · Checking ${selected.path} (L1 + L2)…`:'RUNNING · Checking current workspace…';
  try{
    const report=await api('validate',fileId?{documents,file_id:fileId}:{documents},{signal:controller.signal});
    if(controller.signal.aborted)return;
    if(JSON.stringify(allDocuments())!==snapshot){
      $('validation-report').textContent='STALE_RESULT · Workspace changed; run validation again.';
      showNotice('STALE_RESULT: Workspace changed; run validation again.','error');return;
    }
    const entry=await captureReport(report,snapshot,selected);
    if(controller.signal.aborted){
      $('validation-report').className='result-empty';$('validation-report').textContent='CANCELLED · No validation decision produced.';
      showNotice('CANCELLED: Browser stopped waiting. Server processing may continue until its check finishes.');return;
    }
    if(JSON.stringify(allDocuments())!==snapshot){
      $('validation-report').textContent='STALE_RESULT · Workspace changed; run validation again.';
      showNotice('STALE_RESULT: Workspace changed; run validation again.','error');return;
    }
    state.validation=report;keepReport(entry);
    if(!fileId&&typeof dependencyReceive==='function')dependencyReceive(report);
    showSummary(report);const n=report.summary;
    const decision=n.rejected?'REJECTED':n.review_required?'REVIEW_REQUIRED':'VALID';
    const label=fileId?`${selected.path} (L1 structure/local + L2 available cross-file)`:`${n.documents} workspace documents`;
    showNotice(`${decision} (offline checks) · ${label} · ${n.rejected} rejected · ${n.review_required} need review · ${n.valid} valid`,n.rejected?'error':n.review_required?'':'success');
  }catch(err){
    if(controller.signal.aborted||err.name==='AbortError'){
      $('validation-report').className='result-empty';$('validation-report').textContent='CANCELLED · No validation decision produced.';
      showNotice('CANCELLED: Browser stopped waiting. Server processing may continue until its check finishes.');
    }else{
      $('validation-report').className='result-empty';$('validation-report').textContent=apiError(err);
      showNotice('Validation unavailable: '+apiError(err),'error');
    }
  }finally{
    if(validationController===controller)validationController=null;
    setBusy(button,false);other.disabled=false;$('cancel-validate').hidden=true;
  }
}
function cancelValidation(){if(validationController)validationController.abort();}
function showResolution(data){const parent=$('resolve-report');parent.className='';parent.replaceChildren();const result=data.resolution;const box=card('Resolution candidate',result.snapshot_outcome);box.append(element('p','muted',`${result.actions.length} actions · ${result.policy_selection.decisions.length} policy decisions · Candidate not applied.`));for(const a of result.actions){const row=element('div','finding');row.append(element('span','',a.outcome),element('strong','',a.path),element('div','',`${a.action} · ${a.source} · ${a.note}`));box.append(row)}parent.append(box);
const missing=result.actions.filter(a=>a.action==='REQUEST_SOURCE'||a.outcome==='SOURCE_REQUIRED');
if(missing.length){
  const help=card('Missing source / required input','REVIEW_REQUIRED');
  help.append(element('p','helper','These fields require producer input or an approved resolution source. A loaded JSON example is not a trusted registry lookup.'));
  for(const action of missing.slice(0,25)){
    const row=element('div','finding');row.append(element('strong','',action.path),element('span','',action.note||'Authoritative data required'));help.append(row);
  }
  const options=(data.source_options||[]).filter(src=>missing.some(a=>a.path===src.path));
  help.append(element('p','helper',options.length?`Configured source bindings: ${options.map(src=>src.id+' ('+src.method+')').join(', ')}. Registry access is not connected in this GUI.`:'No registered value-producing provider for these fields in the current resolution catalog. Provide reviewed input in the JSON; do not invent a default.'));
  const controls=element('div','source-actions');
  controls.append(element('button','','Open source document'),element('button','','Import JSON / ZIP…'),element('button','','Revalidate selected (L1 + L2)'));
  controls.children[0].onclick=()=>{selectDoc(data.file_id);switchTab('editor');};
  controls.children[1].onclick=()=>$('files').click();
  controls.children[2].onclick=()=>runValidation(data.file_id);
  help.append(controls);parent.append(help);
}
const findings=card('Post-resolution validation',result.validation.decision);for(const f of result.validation.findings) findings.append(lineItem(f));parent.append(findings);const b=element('button','', 'Apply candidate to selected JSON');b.onclick=()=>{if(current()?.id!==data.file_id){showNotice('Select the original document before applying a candidate','error');return;}updateCurrentText(JSON.stringify(result.candidate,null,2)+'\n');showNotice('Candidate copied into the editor. This does not certify evidence or save to disk.','success');switchTab('editor');};const diff=card('Candidate JSON');diff.append(b,pre(result.candidate));parent.append(diff);}
async function runResolution(){const id=$('resolve-doc').value;if(!id){showNotice('Select a document for resolution','error');return;}const button=$('run-resolve');setBusy(button,true,'Run field resolution');try{const outcome=await api('resolve',{documents:allDocuments(),file_id:id,mode:$('mode').value,include_optional:$('include-optional').checked});state.candidate=outcome;showResolution(outcome);showNotice('Resolution complete — proposed candidate is not automatically applied.','success');}catch(err){$('resolve-report').className='result-empty';$('resolve-report').textContent=err.message;showNotice('Resolution stopped: '+err.message,'error')}finally{setBusy(button,false)}}
function showCompletion(data){const parent=$('completion-report');parent.className='';parent.replaceChildren();if(data.outcome==='CONTRACT_INCONSISTENT'){const box=card('Task contract',data.outcome);for(const f of data.contract.findings)box.append(lineItem(f));parent.append(box);return;}const result=data.evaluation;const summary=card(`Task outcome · ${result.task_id}`,result.outcome);summary.append(element('p','muted',`Reporting: ${result.reporting?.status||'UNKNOWN'} · Verification: ${result.verification?.status||'UNKNOWN'} · Evidence trust: NONE · Runtime admission: NOT ASSESSED`));for(const problem of result.reporting?.problems||[])summary.append(lineItem({severity:'ERROR',code:'FEEDBACK',message:problem}));for(const problem of result.verification?.problems||[])summary.append(lineItem({severity:'UNKNOWN',code:'VERIFICATION',message:problem}));summary.append(element('p','muted',`Historical checkpoint anchors: ${Object.keys(result.reporting?.checkpoint_times||{}).length} · Adapted evidence records: ${result.verification?.adapted_evidence_count||0} (untrusted offline)`));for(const item of result.verification?.later_findings||[])summary.append(lineItem({severity:item.status==='PASS'?'INFO':'ERROR',code:'LATER_EVIDENCE',message:`${item.check_id}: ${item.status} (${item.evidence_id})`}));parent.append(summary);if(result.verification?.gates){const gates=card('Gate decisions',result.verification.gates.decision);for(const gate of result.verification.gates.gates||[]){const row=element('div','finding');row.append(makeBadge(gate.decision),element('strong','',gate.gate),element('div','',JSON.stringify(gate.requirements||[])));gates.append(row)}parent.append(gates);}const raw=card('Full trace · result JSON');raw.append(pre(result));parent.append(raw);}
async function runCompletion(){const id=$('task-doc').value;if(!id){showNotice('Select a task','error');return}const button=$('run-evaluate');setBusy(button,true,'Evaluate task completion');try{const data=await api('evaluate',{documents:allDocuments(),file_id:id,execution_id:$('execution-id').value.trim(),started_at:$('started-at').value.trim(),evaluated_at:$('evaluated-at').value.trim(),max_feedback_age_s:Number($('max-age').value)});showCompletion(data);showNotice('Task evaluation complete. Imported observations remain unauthenticated.','success');}catch(err){$('completion-report').className='result-empty';$('completion-report').textContent=err.message;showNotice('Cannot evaluate: '+err.message,'error')}finally{setBusy(button,false)}}
function showCommandCheck(data){const parent=$('command-report');parent.className='';parent.replaceChildren();const result=data.assessment;const summary=card('Pre-dispatch decision',result.status);summary.append(element('p','muted',`Execution: ${result.target||'NOT_ELIGIBLE'} · Robot-state trust: ${result.robot_state_trust||'NOT_SUPPLIED'} · Dispatch authorized: NO`));if(result.findings?.length){for(const finding of result.findings)summary.append(lineItem(finding));}else for(const reason of result.reasons||[])summary.append(element('div','finding',reason));parent.append(summary);const details=card('Complete command assessment');details.append(pre(data));parent.append(details);}
async function runCommandCheck(){const id=$('command-doc').value;if(!id){showNotice('Select a command document','error');return;}if(!$('command-lifecycle').value){showNotice('Select the actual execution lifecycle','error');return;}const button=$('run-command');setBusy(button,true,'Check before dispatch');try{const data=await api('check-command',{documents:allDocuments(),file_id:id,robot_state_id:$('command-state-doc').value||null,current_state:$('command-lifecycle').value,now:$('command-now').value.trim(),max_age_s:Number($('command-age').value),max_state_age_s:Number($('command-state-age').value)});showCommandCheck(data);showNotice(`Command preflight: ${data.assessment.status}. No command was dispatched.`,data.assessment.status==='REJECTED'?'error':data.assessment.status==='ELIGIBLE_FOR_EXECUTOR_REVIEW'?'success':'');}catch(err){$('command-report').className='result-empty';$('command-report').textContent=err.message;showNotice('Command preflight failed: '+err.message,'error')}finally{setBusy(button,false)}}
async function toBase64(file){const bytes=new Uint8Array(await file.arrayBuffer());let pieces=[];for(let i=0;i<bytes.length;i+=16384)pieces.push(String.fromCharCode(...bytes.subarray(i,i+16384)));return btoa(pieces.join(''));}
async function checkAssets(file){
  if(!file)return;
  const target=$('asset-report');
  target.className='result-empty';target.textContent='Checking explicitly uploaded asset ZIP…';
  try{
    const result=await api('check-assets',{documents:allDocuments(),data_base64:await toBase64(file)});
    target.className='';target.replaceChildren();
    const found=result.assets.filter(a=>a.status==='PRESENT').length;
    target.append(element('p','helper',`${found}/${result.assets.length} declared assets present in uploaded ZIP. ${result.warning}`));
    for(const a of result.assets){
      const line=element('div','finding');line.append(makeBadge(a.status),element('strong','',`${a.environment_id}/${a.asset_id}`),element('span','',a.uri));target.append(line);
    }
    const summary=card('Backbone environment checks',result.assessment.decision);
    for(const finding of result.assessment.findings)summary.append(lineItem(finding));
    target.append(summary);
    showNotice('Asset ZIP presence checked. This is not map registration or physical verification.');
  }catch(err){target.className='result-empty';target.textContent=apiError(err);showNotice('Asset check unavailable: '+apiError(err),'error');}
}
async function importFiles(files){if(!allowHostedProcessing()){showNotice('Import cancelled; no files were sent.');return;}let total=0;const failures=[];for(const file of files){try{let result;if(file.name.toLowerCase().endsWith('.zip'))result=await api('import',{filename:file.name,data_base64:await toBase64(file)});else result=await api('import',{filename:file.name,text:await file.text()});total+=addDocs(result.documents);if(result.skipped)failures.push(`${file.name}: ${result.skipped} entries skipped`);}catch(err){failures.push(`${file.name}: ${err.message}`);}}if(total)showSidebarSource('workspace');showNotice(`Imported ${total} instance documents.${failures.length?' '+failures.join(' | '):''}`,failures.length?'error':'success');}
async function loadDemo(){try{const r=await fetch('/api/demo');const p=await r.json();if(!r.ok||!p.ok)throw new Error(p.error||'Demo unavailable');const total=addDocs(p.result.documents);showSidebarSource('workspace');showNotice(`${p.result.message||'Loaded demo.'} ${total} example documents. Hardware limits and evidence remain unverified.`,p.result.message?.includes('missing')?'error':'success');}catch(err){showNotice(err.message,'error')}}
function selectTemplate() {
  const example=state.templates.find(t=>t.id===$('new-kind').value);
  if(!example)return;
  $('new-name').value=example.filename;
  $('new-description').textContent=(example.description||'Editable local copy.')+
    ' Example: demo/'+example.path+'. Existing IDs/revisions are illustrative and must be reviewed.';
}
async function openNewDialog() {
  try {
    const response=await fetch('/api/templates');const packet=await response.json();
    if(!response.ok||packet.ok===false)throw new Error(packet.error||'Demo template catalog unavailable');
    state.templates=packet.result.templates;
    const selector=$('new-kind');selector.replaceChildren();
    const groups=new Map();
    for(const template of state.templates) {
      if(!groups.has(template.group)){
        const group=document.createElement('optgroup');group.label=template.group;groups.set(template.group,group);selector.append(group);
      }
      const option=element('option','',template.title);option.value=template.id;
      groups.get(template.group).append(option);
    }
    selectTemplate();
    $('new-dialog').showModal();
  }catch(err){showNotice('Cannot open demo templates: '+err.message,'error');}
}

function fieldTree(value,container,path=[],depth=0){if(depth>30){container.append(element('p','muted','Editor nesting limit reached. Use raw JSON.'));return;}if(value!==null&&typeof value==='object') {const isArray=Array.isArray(value);const keys=Object.keys(value);if(path.length){const details=element('details','tree-container');details.open=depth<=1;const title=element('summary','',`${path.at(-1)}  ${isArray?'['+value.length+']':'{'+keys.length+' keys}'}`);details.append(title);container.append(details);container=details;}for(const key of keys){const val=value[key];const next=path.concat(isArray?Number(key):key);if(val!==null&&typeof val==='object'){const slot=element('div','tree-array');fieldTree(val,slot,next,depth+1);container.append(slot);continue;}const line=element('div','tree-row'+(depth===0?' depth1':''));line.append(element('span','tree-key',key));const type=element('select');for(const t of ['string','number','boolean','null']){const opt=element('option','',t);opt.value=t;type.append(opt);}type.value=val===null?'null':typeof val;const input=element('input');input.type='text';input.value=val===null?'null':String(val);input.disabled=val===null;type.onchange=()=>{input.disabled=type.value==='null';input.value=type.value==='null'?'null':type.value==='boolean'?'false':type.value==='number'?'0':'';commitField(next,type.value,input.value)};input.onchange=()=>commitField(next,type.value,input.value);const remove=element('button','tiny-button','×');remove.title='Remove field/item';remove.onclick=()=>mutateField(next,'remove');line.append(type,input,remove);container.append(line);}const add=element('button','tiny-button',isArray?'＋ Add array item':'＋ Add object field');add.onclick=()=>{let key=isArray?null:prompt('New field name (must be unique):');if(!isArray&&(key===null||!key.trim()))return;mutateField(path,'add',key)};container.append(add);return;}}
function setPath(root,path,val,remove=false){let target=root;for(const k of path.slice(0,-1))target=target[k];const last=path.at(-1);if(remove){if(Array.isArray(target))target.splice(last,1);else delete target[last];}else target[last]=val;}
function commitField(path,type,raw){let value;if(type==='null')value=null;else if(type==='string')value=raw;else if(type==='boolean'){if(raw!=='true'&&raw!=='false'){showNotice('Boolean must be true or false','error');return;}value=raw==='true';}else{value=Number(raw);if(!raw.trim()||!Number.isFinite(value)){showNotice('Number must be finite','error');return;}}try{const root=JSON.parse(current().text);setPath(root,path,value);updateCurrentText(JSON.stringify(root,null,2)+'\n');renderFieldEditor(root);}catch(err){showNotice(err.message,'error')}}
function mutateField(path,mode,key){try{const root=JSON.parse(current().text);if(mode==='remove')setPath(root,path,null,true);else{let target=root;for(const p of path)target=target[p];if(Array.isArray(target))target.push(null);else if(Object.hasOwn(target,key)){showNotice('Field already exists','error');return;}else target[key]=null;}updateCurrentText(JSON.stringify(root,null,2)+'\n');renderFieldEditor(root);}catch(err){showNotice(err.message,'error')}}
function renderFieldEditor(data){const node=$('field-editor');node.replaceChildren();if(!data||typeof data!=='object'){node.append(element('p','muted','Field editor requires a JSON object/array.'));return;}fieldTree(data,node);}
async function openFieldEditor(){const doc=current();if(!doc){$('field-editor').replaceChildren();return;}const text=doc.text;const result=await api('format',{text});if(current()?.id!==doc.id||doc.text!==text)return;renderFieldEditor(JSON.parse(result.text));}
async function setEditorMode(mode){if(mode==='fields'){try{await openFieldEditor()}catch(err){showNotice((err.code==='JSON_PARSE_ERROR'?'JSON_PARSE_ERROR: ':'Field editor unavailable: ')+err.message,'error');return;}}state.editor=mode;$('show-text').classList.toggle('chosen',mode==='text');$('show-fields').classList.toggle('chosen',mode==='fields');$('text-editor').hidden=mode!=='text';$('field-editor').hidden=mode!=='fields';}
function removeDocument(id){
  const doc=state.docs.find(item=>item.id===id);if(!doc)return;
  const warning=doc.dirty?' Unsaved edits to this local draft will be lost.':'';
  if(!confirm(`Remove ${doc.path} from the explorer and browser workspace?${warning}\nThe original file on disk will not be deleted.`))return;
  const wasSelected=state.selected===id;
  state.docs=state.docs.filter(item=>item.id!==id);
  if(wasSelected)state.selected=null;
  if(typeof dependencyRemoveDocument==='function')dependencyRemoveDocument(id);
  invalidateResults();
  if(wasSelected&&state.docs.length)selectDoc(state.docs[0].id);
  else{
    if(!state.docs.length){
      $('selected-path').textContent='No document selected';
      $('editor-caption').textContent='Import files to inspect or edit JSON.';
      $('json-text').value='';$('field-editor').replaceChildren();
      updateParseState();
    }
    renderLists();
  }
  showNotice(`Removed ${doc.path} from the browser workspace. Original file not deleted.`);
}
async function refreshConfigurations(){
  try{
    const response=await fetch('/api/configurations');const packet=await response.json();
    if(!response.ok||packet.ok===false)throw new Error(packet.error||'Configuration catalog unavailable');
    state.configurationEntries=packet.result.entries;renderConfigurationLists();
  }catch(err){showNotice('Could not list configuration YAML: '+err.message,'error');}
}
function renderConfigurationLists(){
  for(const group of ['resolution','checks']){
    const source=group==='resolution'?'resolution-config':'checks-config';
    const query=$('filter-'+source).value.trim().toLowerCase();
    const list=$('list-'+source);list.replaceChildren();
    for(const entry of state.configurationEntries.filter(e=>e.group===group&&e.path.toLowerCase().includes(query))){
      const active=state.configuration?.path===entry.path;
      const button=element('button','file-item'+(active?' active':''));button.type='button';
      button.append(element('span','file-type','YML'));
      const detail=element('span');detail.style.minWidth='0';
      detail.append(element('span','name',entry.name),element('span','detail',entry.category+' · '+entry.label));
      button.append(detail);button.onclick=()=>openConfiguration(entry.path);list.append(button);
    }
    if(!list.childElementCount)list.append(element('p','sidebar-hint','No matching packaged configuration files.'));
  }
}
function updateConfigStatus(){
  const doc=state.configuration;
  $('config-status').textContent=doc?(doc.dirty?'Modified copy · not saved':'Source copy · unchanged'):'No configuration selected';
  for(const id of ['config-text','reset-config','validate-config','save-config'])$(id).disabled=!doc;
  if(doc)$('config-text').value=doc.text;
}
async function openConfiguration(path){
  const existing=state.configuration;
  if(existing?.path===path){switchTab('config');return;}
  if(existing?.dirty&&!confirm(`Discard unsaved edits to ${existing.path}?`))return;
  try{
    const response=await fetch('/api/configuration?'+new URLSearchParams({path}));const packet=await response.json();
    if(!response.ok||packet.ok===false)throw new Error(packet.error||'Configuration unavailable');
    const data=packet.result;
    state.configuration={...data,original:data.text,dirty:false};
    $('config-category').textContent=data.category.replaceAll('_',' ').toUpperCase()+' · PACKAGED COPY';
    $('config-path').textContent=data.path;
    updateConfigStatus();renderConfigurationLists();switchTab('config');
    showNotice('Opened packaged YAML as an editable copy. No disk or cloud write has occurred.');
  }catch(err){showNotice('Could not open YAML: '+err.message,'error');}
}
async function validateConfigurationDraft(){
  const doc=state.configuration;if(!doc)return;
  const snapshot=doc.text;
  try{
    const result=await api('configuration/validate',{path:doc.path,text:snapshot});
    if(state.configuration===doc&&doc.text===snapshot)showNotice(result.message,'success');
    else showNotice('YAML changed during validation; rerun for current edits.','error');
  }catch(err){showNotice('YAML validation failed: '+apiError(err),'error');}
}
function install(){fetch('/api/meta').then(r=>r.json()).then(meta=>{state.metadata=meta;$('hosted-privacy-note').hidden=!meta.hosted_mode;$('workbench-mode').textContent=meta.hosted_mode?'Hosted demo':'Offline workbench';configureReportHistory(meta.hosted_mode);if(meta.hosted_mode)$('edit-state').textContent='Edits remain in this browser; processing requests send them to the hosted service';$('package-version').textContent='v'+meta.version;const select=$('kind');select.replaceChildren();for(const kind of ['auto',...meta.kinds]){const opt=element('option','',kind);opt.value=kind;select.append(opt);}renderLists()}).catch(err=>showNotice('Workbench API unavailable: '+err.message,'error'));
$('files').addEventListener('change',async e=>{if(e.target.files?.length)await importFiles(e.target.files);e.target.value='';});
const dropZone=$('import-drop-zone');
const hasFiles=e=>Array.from(e.dataTransfer?.types||[]).includes('Files');
dropZone.addEventListener('dragover',e=>{if(!hasFiles(e))return;e.preventDefault();e.dataTransfer.dropEffect='copy';dropZone.classList.add('drag-over');});
dropZone.addEventListener('dragleave',e=>{if(!dropZone.contains(e.relatedTarget))dropZone.classList.remove('drag-over');});
dropZone.addEventListener('drop',async e=>{if(!hasFiles(e))return;e.preventDefault();dropZone.classList.remove('drag-over');if(e.dataTransfer.files.length)await importFiles(e.dataTransfer.files);});
dropZone.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('files').click();}});
$('demo').onclick=loadDemo;$('filter-files').oninput=renderLists;
for(const button of document.querySelectorAll('[data-source]'))button.onclick=()=>showSidebarSource(button.dataset.source);
for(const button of document.querySelectorAll('[data-file-type]'))button.onclick=()=>{
  state.fileType=button.dataset.fileType;
  for(const item of document.querySelectorAll('[data-file-type]'))item.classList.toggle('active',item===button);
  renderLists();
};
$('refresh-registry').onclick=refreshRegistry;
$('filter-registry').oninput=renderRegistry;
$('registry-import').onclick=()=>$('files').click();
$('register-selected').onclick=registerSelectedRevision;
$('asset-sidebar-check').onclick=()=>{switchTab('validate');$('asset-files').click();};
for(const group of ['resolution-config','checks-config']){
  $('refresh-'+group).onclick=refreshConfigurations;
  $('filter-'+group).oninput=renderConfigurationLists;
}
$('config-text').oninput=e=>{const doc=state.configuration;if(!doc)return;doc.text=e.target.value;doc.dirty=doc.text!==doc.original;$('config-status').textContent=doc.dirty?'Modified copy · not saved':'Source copy · unchanged';};
$('validate-config').onclick=validateConfigurationDraft;
$('save-config').onclick=openSaveDialog;
$('reset-config').onclick=()=>{const doc=state.configuration;if(!doc||!confirm('Discard the current YAML edits?'))return;doc.text=doc.original;doc.dirty=false;updateConfigStatus();};
$('json-text').oninput=e=>updateCurrentText(e.target.value);$('json-text').oninput=e=>updateCurrentText(e.target.value);$('kind').onchange=e=>{const d=current();if(d){d.kind=e.target.value;invalidateResults();renderLists()}};
for(const tab of document.querySelectorAll('.tabs [data-tab]'))tab.onclick=()=>switchTab(tab.dataset.tab);
$('new').onclick=openNewDialog;$('new-kind').onchange=selectTemplate;$('new-form').addEventListener('submit',e=>{if(e.submitter?.value==='cancel')return;const example=state.templates.find(t=>t.id===$('new-kind').value);const path=$('new-name').value.trim();if(!example||!path){e.preventDefault();return;}addDocs([{path,kind:example.kind,text:example.text}]);showSidebarSource('workspace');showNotice('Copied demo/'+example.path+' into a local draft. Update IDs, revisions and assumptions before validation.','success');switchTab('editor');});
$('show-text').onclick=()=>setEditorMode('text');$('show-fields').onclick=()=>setEditorMode('fields');$('format-json').onclick=async()=>{if(!current())return;try{const r=await api('format',{text:current().text});updateCurrentText(r.text);showNotice('Formatted using the strict Backbone JSON parser.','success');}catch(err){showNotice('Cannot format: '+apiError(err),'error')}};
$('download-doc').onclick=openSaveDialog;
$('cancel-save').onclick=()=>$('save-dialog').close();
$('save-as-doc').onclick=()=>saveSelected('save-as');
$('overwrite-doc').onclick=()=>saveSelected('overwrite');
$('download-copy').onclick=()=>saveSelected('download');
$('overwrite-local-config').onclick=()=>saveSelected('package');
document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'&&(state.tab==='config'?state.configuration:current())){
  e.preventDefault();openSaveDialog();
}});
$('export-all').onclick=()=>download('backbone_gui_workspace.json',JSON.stringify({format:'backbone-gui-workspace-v1',documents:allDocuments(),exported_at:new Date().toISOString()},null,2)+'\n');
$('remove-doc').onclick=()=>removeDocument(state.selected);
$('clear').onclick=()=>{if(state.docs.length&&!confirm('Clear all imported/edited documents in this browser?'))return;state.docs=[];state.selected=null;invalidateResults();renderLists();$('selected-path').textContent='No document selected';$('json-text').value='';updateParseState();showNotice('Workspace cleared. No files on disk were altered.')};
$('save-report').onclick=saveReport;
$('check-assets').onclick=()=>$('asset-files').click();
$('asset-files').onchange=async e=>{if(e.target.files?.length)await checkAssets(e.target.files[0]);e.target.value='';};
$('remember-reports').onchange=e=>{
  state.rememberReports=e.target.checked;
  try{localStorage.setItem('backbone-workbench-remember-reports',state.rememberReports?'yes':'no');}catch{}
  reportHistoryReady.then(()=>persistReportHistory());
  $('report-history-hint').textContent=state.rememberReports?'Last five completed reports will be kept in this browser.':'History is session-only; previously stored reports are cleared.';
};
$('clear-report-history').onclick=()=>{state.reportHistory=[];renderReportHistory();reportHistoryReady.then(()=>persistReportHistory());};
$('run-validate').onclick=()=>runValidation();$('validate-selected').onclick=()=>{const doc=current();if(doc)runValidation(doc.id);else showNotice('Select a document to validate.','error');};$('cancel-validate').onclick=cancelValidation;$('run-resolve').onclick=runResolution;$('run-evaluate').onclick=runCompletion;$('run-command').onclick=runCommandCheck;$('task-doc').onchange=refreshFeedbackSummary;
$('resolve-doc').onchange=e=>{const d=state.docs.find(d=>d.id===e.target.value);if(!d)return;try{const sel=state.docs.find(x=>x.kind==='resolution_selection'&&JSON.parse(x.text).document_type===d.kind);if(sel)$('mode').value=JSON.parse(sel.text).resolution_policy.default;}catch{}};
}
install();
