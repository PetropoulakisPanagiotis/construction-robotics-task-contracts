'use strict';
const state = {docs: [], selected: null, sequence: 0, tab: 'editor', editor: 'text', validation: null, candidate: null, metadata: null, templates: []};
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
function renderLists(){const query=$('filter-files').value.trim().toLowerCase();const list=$('file-list');list.replaceChildren();for(const d of state.docs){if(query&&!`${d.path} ${d.kind} ${describe(d)}`.toLowerCase().includes(query))continue;const button=element('button','file-item'+(state.selected===d.id?' active':''));button.type='button';button.draggable=true;button.ondragstart=e=>{if(typeof depStartDrag==='function')depStartDrag(e,d.id);};button.role='option';button.setAttribute('aria-selected',String(state.selected===d.id));const short=element('span','file-type',TYPES[d.kind]||'{}');const details=element('span');details.style.minWidth='0';details.style.flex='1';details.append(element('span','name',d.path.split('/').at(-1)+(d.dirty?' •':'')),element('span','detail',`${d.kind} · ${describe(d)}`));button.append(short,details);button.onclick=()=>{selectDoc(d.id);switchTab('editor')};list.append(button);}$('document-count').textContent=state.docs.length;refreshSelectors();}
function fillSelect(node, docs, label, selected){const last=selected||node.value;node.replaceChildren();const empty=element('option','',label);empty.value='';node.append(empty);for(const d of docs){const opt=element('option','',`${d.path.split('/').at(-1)} · ${describe(d)}`);opt.value=d.id;node.append(opt);}node.value=docs.some(d=>d.id===last)?last:(docs.some(d=>d.id===state.selected)?state.selected:'');}
function refreshSelectors(){fillSelect($('resolve-doc'),state.docs.filter(d=>state.metadata?.schema_by_kind?.[d.kind]||d.kind==='robot_state'),'Select contract', $('resolve-doc').value);fillSelect($('task-doc'),state.docs.filter(d=>d.kind==='task'),'Select task revision', $('task-doc').value);fillSelect($('command-doc'),state.docs.filter(d=>d.kind==='command'),'Select command', $('command-doc').value);fillSelect($('command-state-doc'),state.docs.filter(d=>d.kind==='robot_state'),'No snapshot supplied', $('command-state-doc').value);refreshFeedbackSummary();}
function refreshFeedbackSummary(){const target=state.docs.find(d=>d.id===$('task-doc').value);if(!target){$('feedback-summary').textContent='No task selected';return}let obj;try{obj=JSON.parse(target.text)}catch{$('feedback-summary').textContent='Task JSON is invalid';return}const related=state.docs.filter(d=>{if(d.kind!=='feedback')return false;try{const f=JSON.parse(d.text);return f.task_id===obj.task_id&&f.task_revision===obj.task_revision;}catch{return false}});$('feedback-summary').textContent=`${related.length} matching feedback event(s) uploaded · trust not established`;}
function updateParseState(){const d=current();const status=$('parse-state');if(!d){status.textContent='No document selected';status.className='';return;}try{JSON.parse(d.text);status.textContent='JSON syntax OK (browser only); schema and strict checks not yet run';status.className='valid';}catch(err){status.textContent='JSON_PARSE_ERROR: '+err.message;status.className='invalid';}}
function invalidateResults(){if(typeof dependencyInvalidate==='function')dependencyInvalidate();state.validation=null;state.candidate=null;$('validation-report').className='result-empty';$('validation-report').textContent='Documents changed. Run validation again.';$('resolve-report').className='result-empty';$('resolve-report').textContent='Documents changed. Run resolution again.';$('completion-report').className='result-empty';$('completion-report').textContent='Documents changed. Run completion evaluation again.';}
function updateCurrentText(text){const d=current();if(!d)return;if(d.text!==text)d.dirty=true;d.text=text;$('json-text').value=text;updateParseState();invalidateResults();renderLists();}
function switchTab(name){state.tab=name;for(const button of document.querySelectorAll('.tabs [data-tab]'))button.classList.toggle('active',button.dataset.tab===name);for(const tab of ['editor','resolve','validate','complete','command'])$('panel-'+tab).classList.toggle('active',tab===name);}
function makeBadge(str){return element('span','pill '+str,str);}
function card(title, badge){const box=element('article','result-card');const head=element('div','card-heading');head.append(element('h3','',title));if(badge)head.append(makeBadge(badge));box.append(head);return box;}
function lineItem(finding){const line=element('div','finding');line.append(element('span',finding.severity==='ERROR'?'error':'unknown',finding.severity),element('strong','',finding.code),element('div','',finding.message+(finding.path?' · '+finding.path:'')));return line;}
function pre(data){const block=element('pre','report-pre',JSON.stringify(data,null,2));return block;}
function download(name,text,mime='application/json'){const a=document.createElement('a');const blob=new Blob([text],{type:mime});a.href=URL.createObjectURL(blob);a.download=name.replace(/[\\/]/g,'_');a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);}
function safeName(s){return s.split('/').at(-1).replace(/[?#]/g,'_');}
function jsonFilename(doc){return safeName(doc.path).replace(/\.(yaml|yml)$/i,'.json').replace(/\.json$/i,'')+'.json';}
function openSaveDialog(){
  const doc=current();if(!doc){showNotice('Select a document first.','error');return;}
  $('save-name').textContent=doc.path;
  $('overwrite-doc').disabled=!doc.saveHandle;
  $('save-hint').textContent=doc.saveHandle?
    `Overwrite is available for the file you previously selected: ${doc.saveHandle.name}.`:
    'Imported files cannot be silently overwritten. Save As asks you to choose a destination; your browser confirms replacement of an existing file.';
  $('save-dialog').showModal();
}
async function saveSelected(mode){
  const doc=current();if(!doc)return;
  if(mode==='download'){
    download(jsonFilename(doc),doc.text);$('save-dialog').close();
    showNotice('Download requested. Your browser controls the destination; the original import was not overwritten.');return;
  }
  if(typeof window.showSaveFilePicker!=='function'){
    showNotice('Choose Download copy: this browser does not support choosing a writable file location.','error');return;
  }
  try{
    if(mode==='overwrite'&&!doc.saveHandle){showNotice('Use Save As first to choose a file.','error');return;}
    if(mode==='overwrite'&&!confirm(`Overwrite ${doc.saveHandle.name} with the current local JSON draft?`))return;
    // Open the picker directly from the button click, retaining browser user activation.
    const handle=mode==='overwrite'?doc.saveHandle:await window.showSaveFilePicker({
      suggestedName:jsonFilename(doc),types:[{description:'JSON document',accept:{'application/json':['.json']}}]});
    const writable=await handle.createWritable();
    await writable.write(doc.text);await writable.close();
    doc.saveHandle=handle;doc.dirty=false;
    if(mode==='save-as'&&doc.path!==handle.name){doc.path=handle.name;invalidateResults();}
    $('selected-path').textContent=doc.path;renderLists();$('save-dialog').close();
    showNotice(`Saved ${handle.name}. This saves the JSON draft only; it does not validate or authorize execution.`,'success');
  }catch(err){if(err?.name!=='AbortError')showNotice('Save failed: '+err.message,'error');}
}
function showSummary(result){const parent=$('validation-report');parent.className='';parent.replaceChildren();const data=result.summary;const cards=element('div','summary-cards');for(const [label,val] of [['Documents',data.documents],['Valid',data.valid],['Needs review',data.review_required],['Rejected',data.rejected]]){const item=element('div','metric');item.append(element('b','',val),element('span','',label));cards.append(item)}parent.append(cards);
if(result.links?.length){const connections=card('Exact imported-document references',`${result.links.filter(l=>l.status==='RESOLVED').length}/${result.links.length}`);
for(const link of result.links){const source=state.docs.find(d=>d.id===link.source);const target=state.docs.find(d=>d.id===link.target);const line=element('div','finding');line.append(makeBadge(link.status),element('strong','',source?.path.split('/').at(-1)||'?'),element('div','',`${link.relation} → ${target?.path.split('/').at(-1)||'not loaded/ambiguous'}`));connections.append(line)}parent.append(connections)}
for(const item of result.documents){const box=card(item.path+' · '+item.kind,item.report.decision);const fs=item.report.findings;if(fs.length===0)box.append(element('p','muted','No findings within the supplied validation scope.'));else for(const f of fs.slice(0,60))box.append(lineItem(f));if(fs.length>60)box.append(element('p','muted',`… ${fs.length-60} additional findings not shown`));parent.append(box);}parent.append(element('p','helper',`Scope: ${data.scope}. A VALID document is not proof that a robot can safely execute a task.`));}
async function runValidation(){
  if(validationController)return;
  const documents=allDocuments(),snapshot=JSON.stringify(documents);
  const controller=new AbortController();validationController=controller;
  const button=$('run-validate');setBusy(button,true,'Run all checks');$('validate-selected').disabled=true;
  $('cancel-validate').hidden=false;switchTab('validate');
  $('validation-report').className='result-empty';$('validation-report').textContent='RUNNING · Checking current workspace…';
  try{
    const report=await api('validate',{documents},{signal:controller.signal});
    if(controller.signal.aborted)return;
    if(JSON.stringify(allDocuments())!==snapshot){showNotice('STALE_RESULT: Workspace changed; run validation again.','error');return;}
    state.validation=report;if(typeof dependencyReceive==='function')dependencyReceive(report);
    showSummary(report);const n=report.summary;
    const decision=n.rejected?'REJECTED':n.review_required?'REVIEW_REQUIRED':'VALID';
    showNotice(`${decision} (offline checks) · ${n.documents} documents · ${n.rejected} rejected · ${n.review_required} need review · ${n.valid} valid`,n.rejected?'error':n.review_required?'':'success');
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
    setBusy(button,false);$('validate-selected').disabled=false;$('cancel-validate').hidden=true;
  }
}
function cancelValidation(){if(validationController)validationController.abort();}
function showResolution(data){const parent=$('resolve-report');parent.className='';parent.replaceChildren();const result=data.resolution;const box=card('Resolution candidate',result.snapshot_outcome);box.append(element('p','muted',`${result.actions.length} actions · ${result.policy_selection.decisions.length} policy decisions · Candidate not applied.`));for(const a of result.actions){const row=element('div','finding');row.append(element('span','',a.outcome),element('strong','',a.path),element('div','',`${a.action} · ${a.source} · ${a.note}`));box.append(row)}parent.append(box);const findings=card('Post-resolution validation',result.validation.decision);for(const f of result.validation.findings) findings.append(lineItem(f));parent.append(findings);const b=element('button','', 'Apply candidate to selected JSON');b.onclick=()=>{if(current()?.id!==data.file_id){showNotice('Select the original document before applying a candidate','error');return;}updateCurrentText(JSON.stringify(result.candidate,null,2)+'\n');showNotice('Candidate copied into the editor. This does not certify evidence or save to disk.','success');switchTab('editor');};const diff=card('Candidate JSON');diff.append(b,pre(result.candidate));parent.append(diff);}
async function runResolution(){const id=$('resolve-doc').value;if(!id){showNotice('Select a document for resolution','error');return;}const button=$('run-resolve');setBusy(button,true,'Run field resolution');try{const outcome=await api('resolve',{documents:allDocuments(),file_id:id,mode:$('mode').value,include_optional:$('include-optional').checked});state.candidate=outcome;showResolution(outcome);showNotice('Resolution complete — proposed candidate is not automatically applied.','success');}catch(err){$('resolve-report').className='result-empty';$('resolve-report').textContent=err.message;showNotice('Resolution stopped: '+err.message,'error')}finally{setBusy(button,false)}}
function showCompletion(data){const parent=$('completion-report');parent.className='';parent.replaceChildren();if(data.outcome==='CONTRACT_INCONSISTENT'){const box=card('Task contract',data.outcome);for(const f of data.contract.findings)box.append(lineItem(f));parent.append(box);return;}const result=data.evaluation;const summary=card(`Task outcome · ${result.task_id}`,result.outcome);summary.append(element('p','muted',`Reporting: ${result.reporting?.status||'UNKNOWN'} · Verification: ${result.verification?.status||'UNKNOWN'} · Evidence trust: NONE · Runtime admission: NOT ASSESSED`));for(const problem of result.reporting?.problems||[])summary.append(lineItem({severity:'ERROR',code:'FEEDBACK',message:problem}));for(const problem of result.verification?.problems||[])summary.append(lineItem({severity:'UNKNOWN',code:'VERIFICATION',message:problem}));summary.append(element('p','muted',`Historical checkpoint anchors: ${Object.keys(result.reporting?.checkpoint_times||{}).length} · Adapted evidence records: ${result.verification?.adapted_evidence_count||0} (untrusted offline)`));for(const item of result.verification?.later_findings||[])summary.append(lineItem({severity:item.status==='PASS'?'INFO':'ERROR',code:'LATER_EVIDENCE',message:`${item.check_id}: ${item.status} (${item.evidence_id})`}));parent.append(summary);if(result.verification?.gates){const gates=card('Gate decisions',result.verification.gates.decision);for(const gate of result.verification.gates.gates||[]){const row=element('div','finding');row.append(makeBadge(gate.decision),element('strong','',gate.gate),element('div','',JSON.stringify(gate.requirements||[])));gates.append(row)}parent.append(gates);}const raw=card('Full trace · result JSON');raw.append(pre(result));parent.append(raw);}
async function runCompletion(){const id=$('task-doc').value;if(!id){showNotice('Select a task','error');return}const button=$('run-evaluate');setBusy(button,true,'Evaluate task completion');try{const data=await api('evaluate',{documents:allDocuments(),file_id:id,execution_id:$('execution-id').value.trim(),started_at:$('started-at').value.trim(),evaluated_at:$('evaluated-at').value.trim(),max_feedback_age_s:Number($('max-age').value)});showCompletion(data);showNotice('Task evaluation complete. Imported observations remain unauthenticated.','success');}catch(err){$('completion-report').className='result-empty';$('completion-report').textContent=err.message;showNotice('Cannot evaluate: '+err.message,'error')}finally{setBusy(button,false)}}
function showCommandCheck(data){const parent=$('command-report');parent.className='';parent.replaceChildren();const result=data.assessment;const summary=card('Pre-dispatch decision',result.status);summary.append(element('p','muted',`Execution: ${result.target||'NOT_ELIGIBLE'} · Robot-state trust: ${result.robot_state_trust||'NOT_SUPPLIED'} · Dispatch authorized: NO`));if(result.findings?.length){for(const finding of result.findings)summary.append(lineItem(finding));}else for(const reason of result.reasons||[])summary.append(element('div','finding',reason));parent.append(summary);const details=card('Complete command assessment');details.append(pre(data));parent.append(details);}
async function runCommandCheck(){const id=$('command-doc').value;if(!id){showNotice('Select a command document','error');return;}if(!$('command-lifecycle').value){showNotice('Select the actual execution lifecycle','error');return;}const button=$('run-command');setBusy(button,true,'Check before dispatch');try{const data=await api('check-command',{documents:allDocuments(),file_id:id,robot_state_id:$('command-state-doc').value||null,current_state:$('command-lifecycle').value,now:$('command-now').value.trim(),max_age_s:Number($('command-age').value),max_state_age_s:Number($('command-state-age').value)});showCommandCheck(data);showNotice(`Command preflight: ${data.assessment.status}. No command was dispatched.`,data.assessment.status==='REJECTED'?'error':data.assessment.status==='ELIGIBLE_FOR_EXECUTOR_REVIEW'?'success':'');}catch(err){$('command-report').className='result-empty';$('command-report').textContent=err.message;showNotice('Command preflight failed: '+err.message,'error')}finally{setBusy(button,false)}}
async function toBase64(file){const bytes=new Uint8Array(await file.arrayBuffer());let pieces=[];for(let i=0;i<bytes.length;i+=16384)pieces.push(String.fromCharCode(...bytes.subarray(i,i+16384)));return btoa(pieces.join(''));}
async function importFiles(files){if(!allowHostedProcessing()){showNotice('Import cancelled; no files were sent.');return;}let total=0;const failures=[];for(const file of files){try{let result;if(file.name.toLowerCase().endsWith('.zip'))result=await api('import',{filename:file.name,data_base64:await toBase64(file)});else result=await api('import',{filename:file.name,text:await file.text()});total+=addDocs(result.documents);if(result.skipped)failures.push(`${file.name}: ${result.skipped} entries skipped`);}catch(err){failures.push(`${file.name}: ${err.message}`);}}showNotice(`Imported ${total} instance documents.${failures.length?' '+failures.join(' | '):''}`,failures.length?'error':'success');}
async function loadDemo(){try{const r=await fetch('/api/demo');const p=await r.json();if(!r.ok||!p.ok)throw new Error(p.error||'Demo unavailable');const total=addDocs(p.result.documents);showNotice(`${p.result.message||'Loaded demo.'} ${total} example documents. Hardware limits and evidence remain unverified.`,p.result.message?.includes('missing')?'error':'success');}catch(err){showNotice(err.message,'error')}}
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
function install(){fetch('/api/meta').then(r=>r.json()).then(meta=>{state.metadata=meta;$('hosted-privacy-note').hidden=!meta.hosted_mode;$('workbench-mode').textContent=meta.hosted_mode?'Hosted demo':'Offline workbench';if(meta.hosted_mode)$('edit-state').textContent='Edits remain in this browser; processing requests send them to the hosted service';$('package-version').textContent='v'+meta.version;const select=$('kind');select.replaceChildren();for(const kind of ['auto',...meta.kinds]){const opt=element('option','',kind);opt.value=kind;select.append(opt);}renderLists()}).catch(err=>showNotice('Workbench API unavailable: '+err.message,'error'));
$('files').addEventListener('change',async e=>{if(e.target.files?.length)await importFiles(e.target.files);e.target.value='';});
const dropZone=$('import-drop-zone');
const hasFiles=e=>Array.from(e.dataTransfer?.types||[]).includes('Files');
dropZone.addEventListener('dragover',e=>{if(!hasFiles(e))return;e.preventDefault();e.dataTransfer.dropEffect='copy';dropZone.classList.add('drag-over');});
dropZone.addEventListener('dragleave',e=>{if(!dropZone.contains(e.relatedTarget))dropZone.classList.remove('drag-over');});
dropZone.addEventListener('drop',async e=>{if(!hasFiles(e))return;e.preventDefault();dropZone.classList.remove('drag-over');if(e.dataTransfer.files.length)await importFiles(e.dataTransfer.files);});
dropZone.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('files').click();}});
$('demo').onclick=loadDemo;$('filter-files').oninput=renderLists;$('json-text').oninput=e=>updateCurrentText(e.target.value);$('kind').onchange=e=>{const d=current();if(d){d.kind=e.target.value;invalidateResults();renderLists()}};
for(const tab of document.querySelectorAll('.tabs [data-tab]'))tab.onclick=()=>switchTab(tab.dataset.tab);
$('new').onclick=openNewDialog;$('new-kind').onchange=selectTemplate;$('new-form').addEventListener('submit',e=>{if(e.submitter?.value==='cancel')return;const example=state.templates.find(t=>t.id===$('new-kind').value);const path=$('new-name').value.trim();if(!example||!path){e.preventDefault();return;}addDocs([{path,kind:example.kind,text:example.text}]);showNotice('Copied demo/'+example.path+' into a local draft. Update IDs, revisions and assumptions before validation.','success');switchTab('editor');});
$('show-text').onclick=()=>setEditorMode('text');$('show-fields').onclick=()=>setEditorMode('fields');$('format-json').onclick=async()=>{if(!current())return;try{const r=await api('format',{text:current().text});updateCurrentText(r.text);showNotice('Formatted using the strict Backbone JSON parser.','success');}catch(err){showNotice('Cannot format: '+apiError(err),'error')}};
$('download-doc').onclick=openSaveDialog;
$('cancel-save').onclick=()=>$('save-dialog').close();
$('save-as-doc').onclick=()=>saveSelected('save-as');
$('overwrite-doc').onclick=()=>saveSelected('overwrite');
$('download-copy').onclick=()=>saveSelected('download');
document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'&&current()){
  e.preventDefault();openSaveDialog();
}});
$('export-all').onclick=()=>download('backbone_gui_workspace.json',JSON.stringify({format:'backbone-gui-workspace-v1',documents:allDocuments(),exported_at:new Date().toISOString()},null,2)+'\n');
$('remove-doc').onclick=()=>removeDocument(state.selected);
$('clear').onclick=()=>{if(state.docs.length&&!confirm('Clear all imported/edited documents in this browser?'))return;state.docs=[];state.selected=null;invalidateResults();renderLists();$('selected-path').textContent='No document selected';$('json-text').value='';updateParseState();showNotice('Workspace cleared. No files on disk were altered.')};
$('run-validate').onclick=runValidation;$('validate-selected').onclick=runValidation;$('cancel-validate').onclick=cancelValidation;$('run-resolve').onclick=runResolution;$('run-evaluate').onclick=runCompletion;$('run-command').onclick=runCommandCheck;$('task-doc').onchange=refreshFeedbackSummary;
$('resolve-doc').onchange=e=>{const d=state.docs.find(d=>d.id===e.target.value);if(!d)return;try{const sel=state.docs.find(x=>x.kind==='resolution_selection'&&JSON.parse(x.text).document_type===d.kind);if(sel)$('mode').value=JSON.parse(sel.text).resolution_policy.default;}catch{}};
}
install();
