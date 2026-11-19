'use strict';
/* Read-only relationship view, except for explicit Preview -> Validate -> Apply edits.
 * The existing Backbone validators remain authoritative; links do not confer admission.
 */
const depState = {report:null, focus:null, inspected:null, edge:null, scope:'CONTRACT',
                  choice:'', preview:null, loading:false, error:'', generation:0, refreshTimer:null,
                  pendingRefresh:false, zoom:1, views:{inline:{x:0,y:0},modal:{x:0,y:0}}};
const depSvgNS = 'http://www.w3.org/2000/svg';
function depDoc(id){return state.docs.find(doc=>doc.id===id)||null;}
function depValue(doc){try{const value=JSON.parse(doc.text);return value&&typeof value==='object'&&!Array.isArray(value)?value:null;}catch{return null;}}
function depTitle(doc){return doc?doc.path.split('/').at(-1):'Not imported';}
function depVisible(){return $('dependency-explorer').open||$('dependency-dialog').open;}
function dependencySelectDocument(id){depState.focus=id;depState.inspected=id;depState.edge=null;depState.choice='';depState.preview=null;depRenderAll();}
function dependencyInvalidate(){
  depState.generation++;
  depState.report=null;depState.error='';depState.edge=null;depState.choice='';depState.preview=null;
  clearTimeout(depState.refreshTimer);depRenderAll();
  if(depVisible()){
    if(depState.loading)depState.pendingRefresh=true;
    else depState.refreshTimer=setTimeout(depRefresh,1500);
  }
}
function dependencyRemoveDocument(id){
  if(depState.focus===id)depState.focus=state.selected||state.docs[0]?.id||null;
  if(depState.inspected===id)depState.inspected=depState.focus;
}
function dependencyReceive(report){
  depState.generation++;
  depState.report=report;depState.error='';depState.edge=null;depState.preview=null;
  depRenderAll();
}
async function depRefresh(){
  clearTimeout(depState.refreshTimer);depState.refreshTimer=null;
  if(depState.loading){depState.pendingRefresh=true;return;}
  if(!state.docs.length){depState.report=null;depRenderAll();return;}
  const documents=allDocuments(),snapshot=JSON.stringify(documents);
  const generation=++depState.generation;
  depState.loading=true;depState.error='';depRenderAll();
  try{
    let result;
    for(let attempt=0;attempt<3;attempt++){
      try{
        result=await api('references',{documents},{current:()=>generation===depState.generation});
        break;
      }catch(err){
        if(err.code!=='SERVER_BUSY'||attempt===2)throw err;
        depState.error='SERVER_BUSY: retrying reference lookup…';depRenderAll();
        await new Promise(resolve=>setTimeout(resolve,600*(attempt+1)));
        if(generation!==depState.generation)return;
      }
    }
    if(generation!==depState.generation||JSON.stringify(allDocuments())!==snapshot)return;
    depState.report=result;depState.error='';depState.edge=null;depState.preview=null;
  }catch(err){
    if(generation!==depState.generation||err.name==='AbortError')return;
    depState.error=apiError(err);showNotice('Reference lookup unavailable: '+apiError(err),'error');
  }finally{
    depState.loading=false;
    const again=depState.pendingRefresh;depState.pendingRefresh=false;
    if(again&&depVisible())depState.refreshTimer=setTimeout(depRefresh,900);
    depRenderAll();
  }
}
function depMakeButton(label,handler,cls=''){
  const b=element('button',cls,label);b.type='button';b.onclick=handler;return b;
}
/* Workspace documents can be dragged onto declared reference targets. The server
 * still performs all schema and cross-document checks for any proposed change.
 */
const depDragType='application/x-backbone-document';
function depStartDrag(event,id){
  event.dataTransfer.effectAllowed='copy';
  event.dataTransfer.setData(depDragType,id);
  event.dataTransfer.setData('text/plain',depTitle(depDoc(id)));
}
function depHasDrop(event){
  const types=Array.from(event.dataTransfer?.types||[]);
  return types.includes(depDragType)||types.includes('Files');
}
function depDropTarget(node,handler){
  node.addEventListener('dragover',event=>{
    if(!depHasDrop(event))return;
    event.preventDefault();event.stopPropagation();
    event.dataTransfer.dropEffect='copy';node.classList.add('dep-drop-active');
  });
  node.addEventListener('dragleave',event=>{
    if(!node.contains(event.relatedTarget))node.classList.remove('dep-drop-active');
  });
  node.addEventListener('drop',async event=>{
    if(!depHasDrop(event))return;
    event.preventDefault();event.stopPropagation();node.classList.remove('dep-drop-active');
    await handler(event);
  });
}
function depDropCandidate(link,index,id){
  const doc=depDoc(id);if(!doc)return;
  if(doc.kind!==link.target_kind){
    showNotice(`Wrong document family: expected ${link.target_kind}, received ${doc.kind}. No JSON changed.`,'error');return;
  }
  if(!link.writable){
    const value=depValue(doc);
    const mismatches=Object.entries(link.identity).filter(([key,expected])=>value?.[key]!==expected);
    if(mismatches.length){
      showNotice(`Cannot connect: ${mismatches.map(([key,expected])=>`${key} expected ${JSON.stringify(expected)}, imported ${JSON.stringify(value?.[key]??null)}`).join('; ')}. Read-only identity references cannot be rewritten by dragging.`, 'error');
    }else showNotice('Identity matches this read-only reference. Refresh to inspect it; no document was modified.');
    return;
  }
  const choices=depCandidates(link);
  const matches=choices.map((choice,i)=>({choice,i})).filter(item=>item.choice.docId===id);
  depState.focus=link.source;depState.edge=index;depState.inspected=id;
  depState.choice=matches.length===1?String(matches[0].i):'';
  depState.preview=null;
  if(matches.length===1){
    depPreviewReference(link,index,choices);
  }else{
    depRenderAll();
    showNotice(matches.length?'Select the exact target (for example, which zone) in the inspector.':
      'This document has no supported target identity for the selected reference. No JSON changed.', 'error');
  }
}
async function depDropOnLink(event,link,index){
  const files=Array.from(event.dataTransfer.files||[]);
  if(!files.length){depDropCandidate(link,index,event.dataTransfer.getData(depDragType));return;}
  const previous=depState.focus;
  const count=state.docs.length;
  await importFiles(files);
  const added=state.docs.slice(count);
  if(previous&&depDoc(previous))selectDoc(previous);
  await depRefresh();
  const newIndex=depState.report?.links?.findIndex(item=>item.source===link.source&&
    item.relation===link.relation&&item.target_kind===link.target_kind);
  if(newIndex<0||newIndex===undefined){showNotice('Imported documents; reference has changed. Refresh the explorer.');return;}
  const candidates=added.filter(doc=>doc.kind===link.target_kind);
  if(candidates.length===1)depDropCandidate(depState.report.links[newIndex],newIndex,candidates[0].id);
  else showNotice(`Imported ${added.length} JSON instance(s). Select a compatible target in the inspector to propose a link.`);
}
function depDropPair(draggedId,focusedId){
  if(!depDoc(draggedId)||!depDoc(focusedId)||draggedId===focusedId)return;
  const options=(depState.report?.links||[]).map((link,index)=>({link,index})).filter(({link})=>{
    const source=depDoc(link.source),target=depDoc(focusedId),other=depDoc(draggedId);
    return (link.source===draggedId&&link.target_kind===target?.kind)||
      (link.source===focusedId&&link.target_kind===other?.kind);
  });
  if(options.length===1){
    const {link,index}=options[0];
    depDropCandidate(link,index,link.source===draggedId?focusedId:draggedId);
  }else showNotice(options.length?
    'Several declared references could connect these files. Drop onto a specific reference node.':
    'No supported reference field connects these document types. Dragging does not create arbitrary JSON links.', 'error');
}
function depLine(container,label,value){
  const p=element('p','dep-detail');p.append(element('strong','',label+' '),document.createTextNode(String(value)));container.append(p);
}
function depPath(root,path){let value=root;for(const key of path){if(value===null||typeof value!=='object'||!Object.hasOwn(value,key))return undefined;value=value[key];}return value;}
function depScopeLinks(){
  const links=depState.report?.links||[];
  return links.map((link,index)=>({link,index})).filter(row=>depState.scope==='ALL'||row.link.scope===depState.scope);
}
function depRenderAll(){
  if($('dependency-explorer').open)depRender($('dependency-inline'),false);
  if($('dependency-dialog').open)depRender($('dependency-modal'),true);
}
function depRender(container,expanded){
  container.replaceChildren();
  const header=element('div','dependency-controls');
  header.append(element('h3','',expanded?'Contract Dependency Explorer · expanded':'Connected JSON instances'));
  const filter=element('select');filter.setAttribute('aria-label','Relationship category');
  for(const [value,label] of [['CONTRACT','Contract dependencies'],['EXECUTION','Execution relationships'],['ALL','All relationships']]){
    const option=element('option','',label);option.value=value;filter.append(option);
  }
  filter.value=depState.scope;
  filter.onchange=()=>{depState.scope=filter.value;depState.edge=null;depState.choice='';depState.preview=null;depRenderAll();};
  const refresh=depMakeButton(depState.loading?'↻ Queue refresh':'↻ Refresh',depRefresh);
  header.append(filter,refresh);
  const zoomControls=element('div','dep-zoom-controls');zoomControls.setAttribute('aria-label','Graph zoom controls');
  zoomControls.append(depMakeButton('−',()=>depZoom(-.15),'dep-zoom-button'),
    element('span','dep-zoom-level',`${Math.round(depState.zoom*100)}%`),
    depMakeButton('+',()=>depZoom(.15),'dep-zoom-button'),
    depMakeButton('Reset',()=>depZoom(1-depState.zoom),'dep-zoom-reset'));
  header.append(zoomControls);
  if(expanded)header.append(depMakeButton('Close ✕',()=>{$('dependency-dialog').close();depRenderAll();}));
  else header.append(depMakeButton('⛶ Expand',depOpenDialog));
  container.append(header);
  container.append(element('p','dep-hint',
    'Drop a workspace document onto a reference node to propose a connection. Drop a local file onto the graph to import. ' +
    'Graph links are not validation results; proposed edits must pass Backbone checks.'));
  if(state.docs.length){
    const tray=element('div','dep-file-tray');tray.setAttribute('aria-label','Draggable workspace JSON files');
    for(const doc of state.docs){
      const chip=depMakeButton(depTitle(doc),'','dep-file-chip');
      chip.draggable=true;chip.title=`Drag ${depTitle(doc)} to a reference node, or click to explore`;
      chip.onclick=()=>{depState.focus=doc.id;depState.inspected=doc.id;depState.edge=null;depState.preview=null;depRenderAll();};
      chip.ondragstart=event=>depStartDrag(event,doc.id);
      const entry=element('span','dep-file-entry');
      const remove=depMakeButton('×',()=>removeDocument(doc.id),'dep-file-remove');
      remove.title=`Remove ${depTitle(doc)} from this workspace`;
      remove.setAttribute('aria-label',remove.title);
      entry.append(chip,remove);tray.append(entry);
    }
    container.append(tray);
  }
  const importDrop=element('div','dep-import-drop','Drop JSON / YAML / ZIP files here to import, or drop an existing workspace JSON to explore it.');
  depDropTarget(importDrop,async event=>{
    if(event.dataTransfer.files?.length){await importFiles(event.dataTransfer.files);return;}
    const id=event.dataTransfer.getData(depDragType);
    if(depDoc(id)){depState.focus=id;depState.inspected=id;depState.edge=null;depState.preview=null;depRenderAll();}
  });
  container.append(importDrop);
  if(!state.docs.length){container.append(element('div','result-empty','Import JSON instances or load the demo to explore dependencies.'));return;}
  if(depState.error&&depState.report)container.append(element('div','dep-refresh-error',
    'Reference refresh failed: '+depState.error+'. Showing the previous result; select Refresh to retry.'));
  if(depState.loading&&!depState.report){container.append(element('div','result-empty','Loading declared references…'));return;}
  if(!depState.report){container.append(element('div','result-empty',depState.error?
    'Reference lookup failed: '+depState.error+' — select Refresh to retry.':
    'Connections need a fresh workspace check. Select Refresh.'));return;}
  const focus=depDoc(depState.focus)||current()||state.docs[0];
  if(!focus){container.append(element('p','dep-empty','No document selected.'));return;}
  const rows=depScopeLinks().filter(({link})=>link.source===focus.id||link.target===focus.id);
  const incoming=rows.filter(row=>row.link.target===focus.id);
  const outgoing=rows.filter(row=>row.link.source===focus.id);
  const workspace=element('div','dep-workspace');
  const viewport=element('div','dep-graph-viewport');
  const stage=element('div','dep-graph-stage');
  const graph=element('div','dep-graph');
  const wires=document.createElementNS(depSvgNS,'svg');wires.classList.add('dep-wires');wires.setAttribute('aria-hidden','true');graph.append(wires);
  const before=element('div','dep-side'),middle=element('div','dep-center'),after=element('div','dep-side');
  before.append(element('div','dep-column-label',`INCOMING (${incoming.length})`));
  middle.append(element('div','dep-column-label','SELECTED JSON'));
  after.append(element('div','dep-column-label',`OUTGOING (${outgoing.length})`));
  const focusButton=depMakeButton('',()=>{depState.inspected=focus.id;depState.edge=null;depState.preview=null;depRenderAll();},'dep-node dep-main-node');
  focusButton.dataset.depFocus='1';
  focusButton.append(element('small','',focus.kind),element('b','',depTitle(focus)),element('small','',describe(focus)));
  focusButton.draggable=true;focusButton.ondragstart=event=>depStartDrag(event,focus.id);
  depDropTarget(focusButton,async event=>{
    if(event.dataTransfer.files?.length){await importFiles(event.dataTransfer.files);return;}
    depDropPair(event.dataTransfer.getData(depDragType),focus.id);
  });
  middle.append(focusButton);
  depAddCards(before,incoming,'incoming');depAddCards(after,outgoing,'outgoing');
  graph.append(before,middle,after);
  depDropTarget(graph,async event=>{
    if(event.dataTransfer.files?.length){await importFiles(event.dataTransfer.files);return;}
    const id=event.dataTransfer.getData(depDragType);
    if(depDoc(id)){depState.focus=id;depState.inspected=id;depState.edge=null;depState.preview=null;depRenderAll();}
  });
  const inspector=element('aside','dep-inspector');depInspector(inspector,focus);
  stage.append(graph);viewport.append(stage);
  const view=depState.views[expanded?'modal':'inline'];
  viewport.addEventListener('scroll',()=>{view.x=viewport.scrollLeft;view.y=viewport.scrollTop;},{passive:true});
  depEnablePan(viewport);
  workspace.append(viewport,inspector);container.append(workspace);
  requestAnimationFrame(()=>{
    if(!viewport.isConnected)return;
    graph.style.width=Math.max(840,viewport.clientWidth-2)+'px';
    graph.style.transform=`scale(${depState.zoom})`;
    stage.style.width=graph.offsetWidth*depState.zoom+'px';
    stage.style.height=graph.offsetHeight*depState.zoom+'px';
    viewport.scrollLeft=view.x;viewport.scrollTop=view.y;
    depDrawWires(graph,wires);
  });
}
function depAddCards(column,rows,direction){
  if(!rows.length){column.append(element('div','dep-empty','No '+direction+' links in this filter.'));return;}
  for(const {link,index} of rows.slice(0,38)){
    const otherId=direction==='incoming'?link.source:link.target;
    const other=depDoc(otherId);
    const item=element('div','dep-link-card');item.dataset.depEdge=String(index);item.dataset.depDirection=direction;
    const selected=depState.edge===index;
    const button=depMakeButton('',()=>{
      depState.edge=index;depState.inspected=other?.id||null;
      depState.choice='';depState.preview=null;depRenderAll();
    },'dep-node'+(selected?' selected':'')+(other?'':' dep-placeholder'));
    button.append(element('small','',other?.kind||link.target_kind),
      element('b','',other?depTitle(other):`${link.target_kind} · ${Object.values(link.identity||{}).join(' / ')}`));
    const status=element('span','dep-status '+link.status,`${link.status} · ${link.relation}`);button.append(status);item.append(button);
    if(other){button.draggable=true;button.ondragstart=event=>depStartDrag(event,other.id);}
    if(direction==='outgoing')depDropTarget(button,event=>depDropOnLink(event,link,index));
    if(other)item.append(depMakeButton('Explore this JSON',()=>{
      depState.focus=other.id;depState.inspected=other.id;depState.edge=null;depState.choice='';depState.preview=null;depRenderAll();
    },'dep-follow'));
    column.append(item);
  }
  if(rows.length>38)column.append(element('div','dep-empty',`${rows.length-38} more links (filter to narrow).`));
}
function depZoom(change){
  const previous=depState.zoom;
  depState.zoom=Math.max(.55,Math.min(1.75,Math.round((previous+change)*100)/100));
  if(previous===depState.zoom)return;
  for(const view of Object.values(depState.views)){
    view.x*=depState.zoom/previous;view.y*=depState.zoom/previous;
  }
  depRenderAll();
}
function depEnablePan(viewport){
  let origin=null;
  viewport.addEventListener('pointerdown',event=>{
    if(event.button!==0||!event.target.closest('.dep-graph')||event.target.closest('button,select,input,textarea,a,summary'))return;
    origin={x:event.clientX,y:event.clientY,left:viewport.scrollLeft,top:viewport.scrollTop};
    viewport.setPointerCapture(event.pointerId);viewport.classList.add('panning');
  });
  viewport.addEventListener('pointermove',event=>{
    if(!origin)return;
    viewport.scrollLeft=origin.left-(event.clientX-origin.x);
    viewport.scrollTop=origin.top-(event.clientY-origin.y);
  });
  for(const eventName of ['pointerup','pointercancel','lostpointercapture'])
    viewport.addEventListener(eventName,()=>{origin=null;viewport.classList.remove('panning');});
  viewport.addEventListener('wheel',event=>{
    if(!event.ctrlKey&&!event.metaKey)return;
    event.preventDefault();depZoom(event.deltaY<0?.15:-.15);
  },{passive:false});
}
function depDrawWires(graph,wires){
  if(!graph.isConnected)return;
  wires.replaceChildren();
  const center=graph.querySelector('[data-dep-focus]');if(!center)return;
  const bounds=graph.getBoundingClientRect();const m=center.getBoundingClientRect();
  const scale=depState.zoom;
  for(const item of graph.querySelectorAll('[data-dep-edge]')){
    const b=item.querySelector('.dep-node').getBoundingClientRect();
    const incoming=item.dataset.depDirection==='incoming';
    const x1=((incoming?b.right:m.right)-bounds.left)/scale;
    const x2=((incoming?m.left:b.left)-bounds.left)/scale;
    const y1=((incoming?b.top+b.height/2:m.top+m.height/2)-bounds.top)/scale;
    const y2=((incoming?m.top+m.height/2:b.top+b.height/2)-bounds.top)/scale;
    const link=depState.report?.links?.[Number(item.dataset.depEdge)];if(!link)continue;
    const path=document.createElementNS(depSvgNS,'path');
    const bend=(x1+x2)/2;
    path.setAttribute('d',`M ${x1} ${y1} C ${bend} ${y1}, ${bend} ${y2}, ${x2} ${y2}`);
    path.setAttribute('class','dep-wire '+link.status);wires.append(path);
  }
}
function depInspector(parent,focus){
  parent.append(element('h3','', 'JSON & reference inspector'));
  const row=depState.edge===null?null:depScopeLinks().find(item=>item.index===depState.edge);
  const link=row?.link||null;
  const inspected=depDoc(depState.inspected)||(!link?focus:null);
  if(link){
    const badge=element('span','dep-status '+link.status,link.status);parent.append(badge);
    depLine(parent,'Source:',depTitle(depDoc(link.source)));
    depLine(parent,'Field:',link.relation);
    depLine(parent,'Target:',link.target?depTitle(depDoc(link.target)):`${link.target_kind} · unresolved`);
    depLine(parent,'Expected identity:',JSON.stringify(link.identity));
    if(link.status==='MISSING'||link.status==='AMBIGUOUS'){
      const details=element('div','dep-source-help');
      details.append(element('strong','',link.status==='MISSING'?'Missing reference · source required':'Ambiguous reference · review required'));
      const candidates=link.candidates||[];
      if(candidates.length){
        details.append(element('p','dep-hint','Imported candidates of this family (not necessarily the requested revision):'));
        for(const candidate of candidates){
          const entry=element('div','dep-candidate');
          entry.append(element('span','',candidate.path+' · '+JSON.stringify(candidate.identity)));
          entry.append(depMakeButton('Open',()=>{
            selectDoc(candidate.id);switchTab('editor');$('dependency-dialog').close();
          }));details.append(entry);
        }
      }else details.append(element('p','dep-hint','No matching family candidate is loaded. Import the exact ID and revision; never silently substitute one.'));
      details.append(depMakeButton('Open source',()=>{
        selectDoc(link.source);switchTab('editor');$('dependency-dialog').close();
      }));
      details.append(depMakeButton('Import JSON / ZIP…',()=>{
        if($('dependency-dialog').open)$('dependency-dialog').close();
        $('files').click();
      }));
      details.append(depMakeButton('Revalidate source (L1 + L2)',()=>{
        if($('dependency-dialog').open)$('dependency-dialog').close();
        runValidation(link.source);
      },'run'));
      parent.append(details);
    }
    if(link.status==='CONTEXTUAL')parent.append(element('p','dep-hint','Unique ID match only: the source does not bind an immutable target revision.'));
    if(link.status==='EXTERNAL')parent.append(element('p','dep-hint','Declared external context; no imported authoritative target in this workspace.'));
    if(!link.target)parent.append(element('p','dep-hint','The target is not a loaded JSON document. The JSON below is shown only after selecting a real imported instance.'));
    if(link.writable)depReferenceEditor(parent,link,depState.edge);
  }else parent.append(element('p','dep-hint','Click a connected node to inspect its reference, or explore another JSON.'));
  if(inspected){
    depLine(parent,'Viewing JSON:',depTitle(inspected));
    parent.append(depMakeButton('Open in main editor',()=>{
      selectDoc(inspected.id);switchTab('editor');$('dependency-dialog').close();
      $('dependency-explorer').open=true;
    }));
    parent.append(depMakeButton('Remove from explorer',()=>removeDocument(inspected.id),'dep-remove-action'));
    const details=element('details');details.open=true;
    details.append(element('summary','',`View ${inspected.kind} JSON`));
    details.append(element('pre','',inspected.text));parent.append(details);
  }
}
function depCandidates(link){
  const result=[];
  for(const doc of state.docs){
    if(doc.kind!==link.target_kind)continue;
    const value=depValue(doc);if(!value)continue;
    if(link.target_kind==='semantic_zones'){
      if(!value.zones||typeof value.zones!=='object'||Array.isArray(value.zones))continue;
      for(const zoneId of Object.keys(value.zones))result.push({docId:doc.id,label:`${zoneId} · ${depTitle(doc)}`,value:zoneId});
    }else if(link.target_kind==='verification_policy'){
      if(typeof value.policy_id==='string'&&Number.isSafeInteger(value.policy_revision))
        result.push({docId:doc.id,label:`${value.policy_id} @ ${value.policy_revision} · ${depTitle(doc)}`,
          value:{policy_id:value.policy_id,policy_revision:value.policy_revision}});
    }else if(link.target_kind==='issue_policies'&&typeof value.policy_set_id==='string'){
      result.push({docId:doc.id,label:`${value.policy_set_id} · ${depTitle(doc)}`,value:value.policy_set_id});
    }else if(link.target_kind==='verification_rule'&&typeof value.verification_rule_id==='string'){
      result.push({docId:doc.id,label:`${value.verification_rule_id} · ${depTitle(doc)}`,value:value.verification_rule_id});
    }
  }
  return result;
}
function depReferenceEditor(parent,link,index){
  const choices=depCandidates(link);
  parent.append(element('p','dep-detail','Repair supported reference · preview before modifying local JSON.'));
  const choice=element('select');choice.setAttribute('aria-label','Select target JSON instance');
  const empty=element('option','','Select imported target…');empty.value='';choice.append(empty);
  choices.forEach((item,i)=>{const opt=element('option','',item.label);opt.value=String(i);choice.append(opt);});
  choice.value=depState.choice;choice.onchange=()=>{depState.choice=choice.value;depState.preview=null;depRenderAll();};
  parent.append(choice);
  parent.append(depMakeButton('Preview reference change',()=>depPreviewReference(link,index,choices),''));
  if(!choices.length)parent.append(element('p','dep-hint','Import a matching target contract before repairing this reference.'));
  const preview=depState.preview;
  if(!preview||preview.index!==index)return;
  const box=element('div','dep-proposal'+(preview.validation?(preview.validation.allowed?' success':' failure'):''));
  box.append(element('strong','','Proposed local JSON change'));
  box.append(element('pre','',`${link.relation}\nBefore: ${JSON.stringify(preview.before)}\nAfter:  ${JSON.stringify(preview.after)}`));
  if(!preview.validation){
    box.append(depMakeButton('Validate proposal',depValidateProposal,'run'));
  }else{
    box.append(element('p','dep-detail',preview.validation.message));
    if(preview.validation.allowed)box.append(depMakeButton(preview.validation.review?
      'Apply as local draft (review required)':'Apply validated local edit',depApplyProposal,'run'));
  }
  parent.append(box);
}
function depPreviewReference(link,index,choices){
  const candidate=choices[Number(depState.choice)];
  if(depState.choice===''||!candidate){showNotice('Choose an imported reference target first.','error');return;}
  const source=depDoc(link.source);const root=source&&depValue(source);
  if(!root||!Array.isArray(link.path)||!link.path.length){showNotice('Source JSON cannot be edited until its structure is valid.','error');return;}
  const before=depPath(root,link.path);
  if(before===undefined){showNotice('The reference field no longer exists. Refresh the graph.','error');return;}
  const updated=JSON.parse(JSON.stringify(root));
  setPath(updated,link.path,candidate.value);
  if(JSON.stringify(before)===JSON.stringify(candidate.value)){
    showNotice('The reference already points to this target; nothing to change.');return;
  }
  depState.preview={index,sourceId:source.id,targetId:candidate.docId,path:link.path,
                    snapshot:JSON.stringify(allDocuments()),before,after:candidate.value,
                    text:JSON.stringify(updated,null,2)+'\n',validation:null};
  depRenderAll();
}
async function depValidateProposal(){
  const proposed=depState.preview;if(!proposed)return;
  if(proposed.snapshot!==JSON.stringify(allDocuments())){showNotice('Workspace changed. Preview the reference again.','error');depState.preview=null;depRenderAll();return;}
  proposed.validation={allowed:false,message:'Checking strict schemas and cross-file references…'};
  depRenderAll();
  try{
    const documents=allDocuments().map(doc=>doc.id===proposed.sourceId?{...doc,text:proposed.text}:doc);
    const report=await api('validate',{documents});
    if(depState.preview!==proposed||proposed.snapshot!==JSON.stringify(allDocuments()))return;
    const inspected=report.documents.find(doc=>doc.id===proposed.sourceId);
    const relation=proposed.path.map(String).join('.');
    const resolved=report.links.find(link=>link.source===proposed.sourceId&&link.relation===relation&&
      link.target===proposed.targetId&&['RESOLVED','CONTEXTUAL'].includes(link.status));
    const target=report.documents.find(doc=>doc.id===proposed.targetId);
    const allowed=!!inspected?.schema_valid&&inspected.report.decision!=='REJECTED'&&
      !!target?.schema_valid&&target.report.decision!=='REJECTED'&&!!resolved;
    const review=inspected?.report.decision!=='VALID'||target?.report.decision!=='VALID'||resolved?.status!=='RESOLVED';
    proposed.validation={allowed,review,message:allowed?
      (review?'Draft only: the Backbone reported unresolved checks or an unversioned/contextual reference. ':
        'Offline checks passed for these documents and the exact reference. ')+
      `Source decision: ${inspected.report.decision}; target decision: ${target.report.decision}. `+
      'No runtime admission or evidence verification is implied.':
      `Not applicable: source schema valid=${!!inspected?.schema_valid}; target schema valid=${!!target?.schema_valid}; `+
      `exact target match=${!!resolved}; source decision=${inspected?.report.decision||'UNKNOWN'}; `+
      `target decision=${target?.report.decision||'UNKNOWN'}. Resolve the blocking findings and retry.`};
  }catch(err){if(depState.preview===proposed)proposed.validation={allowed:false,message:'Validation failed: '+err.message};}
  depRenderAll();
}
function depApplyProposal(){
  const proposed=depState.preview;
  if(!proposed?.validation?.allowed||proposed.snapshot!==JSON.stringify(allDocuments())){
    showNotice('Workspace changed or proposal was not validated. Preview again.','error');return;
  }
  selectDoc(proposed.sourceId);updateCurrentText(proposed.text);
  depState.focus=proposed.sourceId;depState.inspected=proposed.sourceId;
  showNotice('Reference edit applied to local JSON only. Use Save JSON to choose a file; unresolved findings still require review.','success');
  depRefresh();
}
function depOpenDialog(){
  if(!state.docs.length){showNotice('Import or load JSON files first.','error');return;}
  if(!depState.focus)depState.focus=state.selected;
  $('dependency-dialog').showModal();depRenderAll();
  if(!depState.report&&!depState.loading)depRefresh();
}
$('dependency-explorer').addEventListener('toggle',()=>{
  if($('dependency-explorer').open&&!depState.report&&!depState.loading)depRefresh();
  else depRenderAll();
});
$('open-dependency-popup').onclick=depOpenDialog;
$('dependency-dialog').addEventListener('close',depRenderAll);
