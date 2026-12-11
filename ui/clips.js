"use strict";
let clipProject="", clipId="", clipEdits={}, clipLineKey="", clipRows=[], clipSegment=0, clipEnd=null;
let clipTime=0;
let remainingPreview=[];
let clipUndoStack=[], clipFacts=[], seamResults=null, seamPlan="";
let clipImportMode="local";
const clipChecks=new Set();
const clipDefault={title:"新短片",hook:"",layout:"auto",caption:"highlight",placement:"auto"};
const clipRoles={hook:"开场",context:"案例背景",explain:"机制解释",end:"收尾"};
const clipFieldPresets={property:"房源带看",general:"日常讲解"};
const losslessDialog=$("clipLosslessDialog");
let losslessRequest=null;
const modelDialog=$("clipModelDialog");
const modelPreference="shotbench-clip-model-provider";
let activeClipModel=localStorage.getItem(modelPreference)||"";
const clipModePreference="shotbench-clip-selection-mode";
if(activeClipModel&&localStorage.getItem(clipModePreference)==="model")$("clipSelectionMode").value="model";
let clipModelCatalog={providers:[],profiles:{},local_available:false};
let clipModelRefresh=null,clipModelWorking=false;
let clipSubtitleCapability=false,clipSubtitleConsentScope="",clipSubtitleWorking=false;
let clipSubtitleReview=null;
let clipReviewExport="",clipReviewEnd=null,clipReviewFrame=null;

function clipStamp(sec){
  const units=Math.floor(sec);
  return Math.floor(units/60)+":"+String(units%60).padStart(2,"0");
}
function paintClipWorkflow(step){
  for(const item of $("clips").querySelectorAll("[data-clip-step]")){
    if(item.dataset.clipStep===step)item.setAttribute("aria-current","step");
    else item.removeAttribute("aria-current");
  }
}
function paintClipTask(label,state="busy"){
  const task=$("clipTask");
  if(task.textContent!==label)task.textContent=label;
  task.dataset.state=state;
  task.hidden=!label;
}
function fieldPresetLabel(plan){
  return Object.hasOwn(clipFieldPresets,plan?.preset)?clipFieldPresets[plan.preset]:"";
}
const clipToolButtons=[...$("clips").querySelectorAll("[data-clip-tool]")];
let clipTool="complete";
for(const button of clipToolButtons)button.onclick=()=>{
  if(busy)return;
  setClipTool(button.dataset.clipTool);
};
function setClipTool(tool){
  clipTool=tool;
  for(const button of clipToolButtons){
    const active=button.dataset.clipTool===tool;
    button.setAttribute("aria-pressed",String(active));
    $(button.getAttribute("aria-controls")).hidden=!active;
  }
  const labels={complete:"生成成片",candidate:"生成候选",field:"生成方案"};
  $("clips").querySelector('[data-clip-step="generate"]').textContent=labels[tool];
  $("clipMethod").hidden=tool==="complete";
}
setClipTool(clipTool);
function isCompleteClip(item){
  return Boolean(item?.id&&(item.id===p.clips?.complete_id||item.complete));
}
function latestCompleteClip(){
  const items=p.clips?.items||[];
  return items.find(item=>item.id===p.clips.complete_id)||items.find(isCompleteClip);
}
function paintLatestCompleteClip(item){
  $("clipCompleteLast").hidden=!item;
  if(!item)return;
  const verified=item.complete?.complete===true&&item.export;
  $("clipCompleteLastStatus").textContent=verified?completeScope(item.complete.scope):item.export?"待复核成片":"待复核方案";
  $("clipCompleteLastTitle").textContent=item.title;
  $("clipCompleteOpen").textContent=item.export?"查看成片":"查看方案";
}
function completeScope(scope){
  return ({mainline:"长片主线",route:"空间导览",question:"访谈问答",comparison:"对照解释",topic:"单题成片",
    procedure:"实操教程",visual:"镜头成片"})[scope]||"完整成片";
}
$("clipCompleteOpen").onclick=()=>{
  if(busy)return;
  const item=latestCompleteClip();
  if(!item)return;
  openClip(item);
  paintClipList();
  focusCompleteClip(item);
};
function focusCompleteClip(item){
  if(tab!=="clips")return;
  const button=item.export?$("clipPlayOutput"):$("clipCompletePlanTitle");
  button.focus({preventScroll:true});
  button.scrollIntoView({block:"nearest"});
}
$("clipFieldPreset").onchange=()=>{
  $("clipFieldFocus").placeholder=$("clipFieldPreset").value==="property"?"如采光、动线或费用":"如先讲清结论和依据";
};
function setClipSelectionMode(mode){
  $("clipSelectionMode").value=mode;
  localStorage.setItem(clipModePreference,mode);
  $("clipModelConsent").checked=false;
  if(mode==="rules")$("clipAi").checked=false;
  paintClipModelSettings();
}
function paintClips(){
  if(clipProject!==p.id){
    const query=new URLSearchParams(location.search);
    clipProject=p.id;clipId=query.get("project")===p.id?query.get("clip")||"":"";
    clipTime=0;clipChecks.clear();$("clipFocus").value="";$("clipFieldFocus").value="";$("clipCompleteFocus").value="";
    resetClipVisualMarks();
    $("clipModelConsent").checked=false;
    clearSubtitleConsents();
    $("clipModelKey").value="";
    if(!busy)paintClipTask("");
  }
  const a=p.source;
  paintLosslessHistory();
  const sourceLabel=a?a.name+" · "+clipStamp(a.duration):"";
  $("clipSource").textContent=sourceLabel;
  $("clipSource").title=sourceLabel;
  const credit=a?.file==="source.mp4"&&p.demo_credit;
  $("clipSourceCredit").hidden=!credit;
  if(credit){
    $("clipSourceAuthor").textContent=credit.author||"";
    $("clipSourceLicense").textContent=credit.license||"查看许可";
    for(const [id,target] of [["clipSourceOriginal",credit.source_url],["clipSourceLicense",credit.license_url]]){
      const link=$(id),url=httpsLink(target);
      link.hidden=!url;
      if(url)link.href=url;else link.removeAttribute("href");
    }
  }
  $("clipImportToggle").hidden=!a;
  showClipImport(!a);
  $("clipWorkspace").hidden=!a;
  const video=$("clipOriginal"),sourceUrl=a?path("/asset/"+a.file):"";
  if(video.getAttribute("src")!==sourceUrl)clearSubtitleConsents();
  setPlayer(video,sourceUrl);
  updateClipRows();
  const all=p.clips?.items||[];
  const complete=latestCompleteClip();
  paintLatestCompleteClip(complete);
  const method=p.clips?.method||"";
  $("clipMethod").textContent=Object.values(clipFieldPresets).some(label=>method==="实拍成片 · "+label)?"":method;
  if(!all.some(s=>s.id===clipId))clipId=(complete||all[0])?.id||"";
  paintClipList();
  const item=all.find(s=>s.id===clipId);
  $("clipEditor").hidden=!item;
  paintClipWorkflow(!a?"import":item?.export?"export":item?"review":"generate");
  if(item)openClip(item);
  else {
    setClipOutput(null);
    $("clipPlay").disabled=true;
    $("clipPlayAll").disabled=true;
    $("clipRange").hidden=true;
  }
}
function updateClipRows(){
  clipRows=[];
  for(const r of p.rows){
    const words=[];
    if(r.tokens?.length && r.tokens.length===r.times?.length){
      for(const [i,t] of r.tokens.entries()){
        if(t.startsWith("<")||!t.trim())continue;
        const at=Math.max(r.start,Math.min(r.times[i],r.end));
        const text=t.replaceAll("▁"," ");
        if(/^[。！？.!?，、；：,;:]$/.test(text.trim())&&words.length){words.at(-1).text+=text.trim();continue;}
        if(words.length)words.at(-1).end=Math.min(at,words.at(-1).start+.62);
        words.push({text,start:at,end:Math.min(r.end,at+.6)});
      }
    }
    if(!words.length){clipRows.push({...r,words:[]});continue;}
    let part=[],partIndex=0;
    function add(){
      clipRows.push({
        start:part[0].start,end:Math.max(part[0].start+.02,part.at(-1).end),
        text:part.map(w=>w.text).join("").trim(),words:part,
        translation:r.phrase_translations?.[partIndex],
      });
      partIndex+=1;
      part=[];
    }
    for(const w of words){
      part.push(w);
      if(part.length>=21||(part.length>5&&/[。！？.!?，、；：,;:]$/.test(w.text)))add();
    }
    if(part.length)add();
  }
  clipRows.sort((a,b)=>a.start-b.start);
  paintClipSubtitleTools();
  paintSourceCaptions();
}
function paintSourceCaptions(){
  const at=$("clipOriginal").currentTime;
  let low=0,high=clipRows.length;
  while(low<high){
    const middle=Math.floor((low+high)/2);
    if(clipRows[middle].start<=at)low=middle+1;
    else high=middle;
  }
  const row=clipRows[low-1];
  const visible=!!row?.translation&&at<row.end;
  $("clipSourceCaptions").hidden=!visible;
  if(!visible)return;
  const speech=$("clipSourceSpeech"),translation=$("clipSourceTranslation");
  if(speech.textContent!==row.text)speech.textContent=row.text;
  if(translation.textContent!==row.translation)translation.textContent=row.translation;
}
function showClipImport(open){
  $("clipImportOptions").hidden=!open;
  $("clipLocal").hidden=clipImportMode!=="local";
  $("clipLink").hidden=clipImportMode!=="link";
  $("clipImportToggle").setAttribute("aria-expanded",String(open));
  $("clipImportToggle").textContent=open?"收起导入":"更换素材";
  for(const button of document.querySelectorAll("[data-clip-import]")){
    button.setAttribute("aria-pressed",String(button.dataset.clipImport===clipImportMode));
  }
}
function clipModelEndpoint(value){
  let url;
  try{url=new URL(value.trim());}
  catch{throw Error("请填写完整的服务地址。");}
  const loopback=["localhost","127.0.0.1","[::1]"].includes(url.hostname);
  if(!url.hostname||url.username||url.password||url.href.includes("?")||url.href.includes("#")||
      (url.protocol!=="https:"&&!(url.protocol==="http:"&&loopback))){
    throw Error("服务地址须使用 HTTPS，本机可使用 HTTP。请去掉用户名、密码、查询参数及片段。");
  }
  const baseURL=url.href.replace(/\/+$/,"").replace(/\/chat\/completions$/,"");
  return {baseURL,remote:!loopback};
}
function paintClipModelSettings(){
  const useModel=$("clipSelectionMode").value==="model";
  const provider=clipModelProvider(activeClipModel);
  const profile=clipModelCatalog.profiles[activeClipModel];
  const ready=provider&&(provider.id==="local"?clipModelCatalog.local_available:!!profile&&(!provider.key_required||profile.key_saved));
  $("clipModelSettings").hidden=!useModel;
  $("clipAiOption").hidden=useModel;
  $("clipAiUnavailable").hidden=useModel||!$("clipAi").disabled;
  $("clipModelSelection").textContent=ready?provider.label+(profile?.model?" · "+profile.model:""):
    provider?provider.label+"尚未配置，请打开模型设置。":"请在「模型设置」中选择服务。";
  $("clipModelRemote").hidden=!ready||!useModel||!clipProfileIsRemote(provider,profile);
  paintClipSubtitleTools();
}
function subtitleProvider(){
  if(clipModelCatalog.subtitle_offline_available)return {label:"本机离线字幕",ready:true,remote:false};
  const id=activeClipModel;
  const provider=clipModelProvider(id),profile=clipModelCatalog.profiles[id];
  const ready=provider&&(id==="local"?subtitleLocalAvailable():!!profile&&(!provider.key_required||profile.key_saved));
  return {label:ready?provider.label+(profile?.model?" · "+profile.model:""):"可导入译文 SRT，或使用离线补译。",
    ready,remote:ready&&clipProfileIsRemote(provider,profile)};
}
function clearSubtitleConsents(){
  $("clipTranslateConsent").checked=false;
  $("clipTranslateCurrentConsent").checked=false;
}
function canTranslateSelectedClip(){
  return clipSubtitleCapability||clipModelCatalog.clip_subtitle_translation===true;
}
function subtitleDraftKey(segments,edits={}){
  return JSON.stringify([segments.map(segment=>[segment.start,segment.end]),Object.entries(edits).sort()]);
}
function paintSelectedClipSubtitleTools(segments=takeSegments()){
  $("clipSubtitleOptions").hidden=!canTranslateSelectedClip();
  if($("clipSubtitleOptions").hidden||!p?.source){
    if(clipSubtitleReview)closeClipSubtitleReview(true);
    return;
  }
  const key=subtitleDraftKey(segments,clipEdits);
  const scope=JSON.stringify([p.id,p.source.file,clipId,key]);
  if(scope!==clipSubtitleConsentScope){
    clipSubtitleConsentScope=scope;
    $("clipTranslateCurrentConsent").checked=false;
  }
  if(clipSubtitleReview&&!isClipSubtitleScope(clipSubtitleReview.scope,true))closeClipSubtitleReview(true);
  const saved=p.clips?.items?.find(item=>item.id===clipId);
  const current=saved&&subtitleDraftKey(saved.segments,saved.edits||{})===key;
  const coverage=current?saved.subtitle_coverage:null;
  const overlap=clipRows.some(row=>/[A-Za-z\u3041-\u30ff\u3400-\u9fff]/.test(clipEdits[row.start.toFixed(3)]??row.text)&&
    segments.some(segment=>row.start<segment.end&&row.end>segment.start));
  const total=coverage?.total, missing=coverage?.missing;
  const complete=Number.isInteger(total)&&total>0&&missing===0;
  const empty=Number.isInteger(total)?total===0:!overlap;
  const bilingual=$("clipSubtitleMode").value==="bilingual";
  const message=empty?"当前剪辑范围没有可翻译的字幕。":complete?"当前剪辑的译文已齐。":
    Number.isInteger(missing)&&missing>0?"当前剪辑缺少 "+missing+" 条译文。":"尚未核对当前剪辑范围的译文。";
  const status=message+(bilingual&&!complete&&!empty?" 导出时在本机补译，待核对的句子保留原文。":"");
  if($("clipSubtitleCoverage").textContent!==status)$("clipSubtitleCoverage").textContent=status;
  const provider=subtitleProvider();
  $("clipTranslateCurrent").disabled=empty||complete||clipSubtitleWorking;
  $("clipSubtitleReviewOpen").disabled=empty;
  $("clipTranslateCurrentModel").textContent=provider.label;
  $("clipTranslateCurrentModel").parentElement.hidden=empty||complete;
  $("clipSubtitleModelSetup").hidden=!!provider.ready;
  $("clipTranslateCurrentRemote").hidden=empty||complete||!provider.remote;
}
function paintClipSubtitleTools(){
  const missing=p?.source&&clipRows.some(row=>!row.translation&&!(row.subtitle_tracks?.zh&&row.subtitle_tracks?.en)&&
    /[A-Za-z\u3041-\u30ff\u3400-\u9fff]/.test(row.text));
  const provider=subtitleProvider();
  $("clipSubtitleTools").hidden=!missing;
  $("clipTranslateModel").textContent=provider.label;
  $("clipTranslateRemote").hidden=!provider.remote;
  paintSelectedClipSubtitleTools();
}
function subtitleLocalAvailable(){
  return clipModelCatalog.subtitle_local_available??clipModelCatalog.local_available;
}
function syncClipModelStatus(status){
  const unavailable=status.optional_tools?.story_model===false;
  clipSubtitleCapability=status.clip_subtitle_translation===true;
  $("clipAi").disabled=unavailable;
  if(unavailable)$("clipAi").checked=false;
  paintClipModelSettings();
}
function clipModelProvider(id){return clipModelCatalog.providers.find(provider=>provider.id===id);}
function clipProfileIsRemote(provider,profile){
  if(provider.id==="local")return false;
  try{return clipModelEndpoint(profile?.base_url||provider.base_url||"").remote;}
  catch{return provider.remote===true;}
}
function setActiveClipModel(id){
  activeClipModel=id;
  if(id)localStorage.setItem(modelPreference,id);else localStorage.removeItem(modelPreference);
  $("clipModelConsent").checked=false;
  clearSubtitleConsents();
  paintClipModelSettings();
}
function loadClipModels(){
  if(!clipModelRefresh){
    clipModelRefresh=api("/api/clip-models").then(data=>{
      const previous=clipModelCatalog.profiles[activeClipModel];
      const profile=data.profiles?.[activeClipModel];
      if(previous?.base_url!==profile?.base_url||previous?.model!==profile?.model){
        $("clipModelConsent").checked=false;
        clearSubtitleConsents();
      }
      clipModelCatalog=data;
      paintClipModelSettings();
    }).finally(()=>{clipModelRefresh=null;});
  }
  return clipModelRefresh;
}
function describeClipModel(text,error=false){
  const status=$("clipModelStatus");
  status.textContent=text;
  status.dataset.error=String(error);
}
function paintClipModelForm(){
  const provider=clipModelProvider($("clipModelProvider").value);
  const profile=provider&&clipModelCatalog.profiles[provider.id];
  const local=provider?.id==="local";
  const external=!!provider&&!local;
  const localSelection=clipModelCatalog.local_available,localTranslation=subtitleLocalAvailable();
  $("clipModelLocalNote").hidden=!local;
  $("clipModelLocalNote").textContent=localSelection&&localTranslation?"在这台电脑上分析逐字稿和翻译字幕。":
    localSelection?"在这台电脑上分析逐字稿。":localTranslation?"在这台电脑上翻译字幕。":"这台电脑尚未配置 Qwen。";
  $("clipModelCompatible").hidden=!external;
  $("clipModelURL").value=profile?.base_url||provider?.base_url||"";
  $("clipModelURL").readOnly=provider?.editable_url===false;
  $("clipModelName").value=profile?.model||provider?.default_model||"";
  $("clipModelKey").value="";
  $("clipModelKey").placeholder=profile?.key_saved?"留空继续使用已保存的密钥":provider?.key_required?"输入服务商 API 密钥":"可选";
  $("clipModelSaved").hidden=!profile?.key_saved;
  $("clipModelTest").hidden=!external;
  $("clipModelForget").hidden=!profile||local;
  $("clipModelForget").textContent="删除已保存配置";
  $("clipModelSave").disabled=local&&!localSelection&&!localTranslation;
  $("clipModelSave").textContent=!provider?"使用本地规则":local?"使用本机 Qwen":"保存并使用";
  const link=$("clipModelConsole");
  try{
    const target=new URL(provider?.console_url||"");
    if(target.protocol!=="https:"||target.username||target.password)throw Error();
    link.href=target.href;link.hidden=false;
  }catch{link.hidden=true;link.removeAttribute("href");}
}
async function openClipModelSettings(){
  if(modelDialog.open)return;
  if(busy)return;
  $("clipModelOpen").focus({preventScroll:true});
  modelDialog.showModal();
  $("clipModelProvider").replaceChildren(new Option("不使用大模型",""));
  paintClipModelForm();
  describeClipModel("正在载入模型服务…");
  try{
    await loadClipModels();
    if(!modelDialog.open)return;
    for(const provider of clipModelCatalog.providers)$("clipModelProvider").add(new Option(provider.label,provider.id));
    $("clipModelProvider").value=clipModelProvider(activeClipModel)?activeClipModel:"";
    paintClipModelForm();
    describeClipModel("");
    $("clipModelProvider").focus();
  }catch(e){describeClipModel(e.message,true);}
}
async function changeClipModel(action){
  if(clipModelWorking)return;
  const provider=clipModelProvider($("clipModelProvider").value);
  if(!provider){
    if(action!=="save")return;
    setActiveClipModel("");
    setClipSelectionMode("rules");
    modelDialog.close();
    return;
  }
  if(provider.id==="local"){
    if(!clipModelCatalog.local_available&&!subtitleLocalAvailable())return;
    setActiveClipModel(provider.id);
    setClipSelectionMode(clipModelCatalog.local_available?"model":"rules");
    modelDialog.close();
    return;
  }
  const controls=[...$("clipModelForm").querySelectorAll("input,select,button")];
  try{
    let payload={};
    if(action!=="forget"){
      const url=clipModelEndpoint($("clipModelURL").value);
      const name=$("clipModelName").value.trim(),key=$("clipModelKey").value.trim();
      const profile=clipModelCatalog.profiles[provider.id];
      const sameAddress=!!profile&&clipModelEndpoint(profile.base_url).baseURL===url.baseURL;
      if(!name)throw Error("请填写服务支持的模型名称。");
      if(!key&&((provider.key_required&&!profile?.key_saved)||(profile?.key_saved&&!sameAddress))){
        throw Error("请为此服务地址输入 API 密钥。");
      }
      payload={base_url:url.baseURL,model:name};
      if(key)payload.api_key=key;
    }
    clipModelWorking=true;
    controls.forEach(control=>{control.disabled=true;});
    $("clipModelClose").disabled=true;
    $("clipModelForm").setAttribute("aria-busy","true");
    describeClipModel(action==="test"?"正在测试连接…":action==="save"?"正在保存配置…":"正在删除配置…");
    const result=await api("/api/clip-models/"+encodeURIComponent(provider.id)+"/"+action,payload);
    if(result.ok!==true)throw Error("操作未完成，请重试。");
    if(action==="test"){
      describeClipModel(result.message||"连接成功。");
    }else if(action==="save"){
      clipModelCatalog.profiles[provider.id]=result.profile;
      setActiveClipModel(provider.id);
      setClipSelectionMode("model");
      paintClipModelForm();
      describeClipModel("配置已保存，选段将使用 "+provider.label+"。");
    }else{
      delete clipModelCatalog.profiles[provider.id];
      if(activeClipModel===provider.id){
        setActiveClipModel("");
        setClipSelectionMode("rules");
      }
      paintClipModelForm();
      describeClipModel("已删除配置和密钥。");
    }
  }catch(e){describeClipModel(e.message,true);}
  finally{
    if(clipModelWorking){
      clipModelWorking=false;
      controls.forEach(control=>{control.disabled=false;});
      $("clipModelClose").disabled=false;
      $("clipModelForm").removeAttribute("aria-busy");
    }
  }
}
function clipCandidateSettings(){
  const settings={
    count:Number($("clipCount").value),maximum:Number($("clipMax").value),focus:$("clipFocus").value.trim(),
  };
  if($("clipSelectionMode").value==="rules"){
    if($("clipAi").checked&&!$("clipAi").disabled)return {...settings,ai:true};
    return {...settings,mode:"rules"};
  }
  return {...settings,mode:"model",model:clipModelRequest(activeClipModel,$("clipModelConsent"))};
}
function clipModelRequest(id,consent,localAvailable=clipModelCatalog.local_available){
  const provider=clipModelProvider(id),profile=clipModelCatalog.profiles[id];
  if(!provider)throw Error("请在「模型设置」中选择服务。");
  if(provider.id==="local"&&!localAvailable)throw Error("本机 Qwen 尚未配置，请打开模型设置检查。");
  if(provider.id!=="local"&&(!profile||(provider.key_required&&!profile.key_saved)))throw Error("请先在模型设置中保存服务配置。");
  const remote=clipProfileIsRemote(provider,profile);
  if(remote&&!consent.checked){
    consent.focus();
    throw Error("向远程服务发送逐字稿前，请勾选本次授权。");
  }
  const model={provider:provider.id,use_saved:true};
  if(remote)model.allow_remote=true;
  return model;
}
$("clipSelectionMode").onchange=()=>setClipSelectionMode($("clipSelectionMode").value);
$("clipModelOpen").onclick=openClipModelSettings;
$("clipModelClose").onclick=()=>modelDialog.close();
$("clipModelProvider").onchange=()=>{paintClipModelForm();describeClipModel("");};
$("clipModelURL").oninput=()=>{$("clipModelKey").value="";describeClipModel("");};
$("clipModelName").oninput=()=>describeClipModel("");
$("clipModelKey").oninput=()=>describeClipModel("");
$("clipModelTest").onclick=()=>changeClipModel("test");
$("clipModelForget").onclick=()=>changeClipModel("forget");
$("clipModelForm").onsubmit=event=>{event.preventDefault();return changeClipModel("save");};
modelDialog.addEventListener("cancel",event=>{if(clipModelWorking)event.preventDefault();});
modelDialog.addEventListener("close",()=>{$("clipModelKey").value="";});
$("clipImportToggle").onclick=()=>showClipImport($("clipImportOptions").hidden);
for(const button of document.querySelectorAll("[data-clip-import]")){
  button.onclick=()=>{
    clipImportMode=button.dataset.clipImport;
    showClipImport(true);
  };
}
const clipEditorTabs=[...document.querySelectorAll("[data-clip-panel]")];
function selectClipPanel(tab){
  for(const button of clipEditorTabs){
    const selected=button===tab;
    button.setAttribute("aria-selected",String(selected));
    button.tabIndex=selected?0:-1;
    $(button.dataset.clipPanel).hidden=!selected;
  }
  if(tab.dataset.clipPanel==="clipTranscriptPanel")paintTranscript($("clipOriginal").currentTime);
}
for(const [index,button] of clipEditorTabs.entries()){
  button.onclick=()=>selectClipPanel(button);
  button.onkeydown=event=>{
    const last=clipEditorTabs.length-1;
    const next={ArrowLeft:(index+last)%(last+1),ArrowRight:(index+1)%(last+1),Home:0,End:last}[event.key];
    if(next===undefined)return;
    event.preventDefault();
    selectClipPanel(clipEditorTabs[next]);
    clipEditorTabs[next].focus();
  };
}
function updateClipBatch(){
  $("clipBatch").disabled=!clipChecks.size;
  $("clipBatch").textContent=clipChecks.size?"导出 "+clipChecks.size+" 条":"批量导出";
}
function paintClipList(){
  const box=$("clipItems");box.replaceChildren();
  const items=(p.clips?.items||[]).filter(item=>!isCompleteClip(item));
  const validIds=new Set(items.map(item=>item.id));
  for(const id of clipChecks)if(!validIds.has(id))clipChecks.delete(id);
  $("clipCandidateCount").textContent=items.length;
  updateClipBatch();
  if(!items.length)box.append(node("p","生成候选，或手动选段。","clip-list-empty"));
  for(const item of items){
    const card=node("div",undefined,"clip-card");
    const check=node("input");check.type="checkbox";check.checked=clipChecks.has(item.id);
    check.setAttribute("aria-label","选中 "+item.title);
    check.onchange=()=>{
      if(check.checked)clipChecks.add(item.id);else clipChecks.delete(item.id);
      updateClipBatch();
    };
    const button=node("button",undefined,"choice"+(item.id===clipId?" current":""));
    const title=node("span",item.title,"clip-card-title");
    title.title=item.title;button.append(title);
    const at=item.segments[0], duration=item.segments.reduce((a,s)=>a+s.end-s.start,0);
    const range=clipStamp(at.start)+"–"+clipStamp(at.end);
    const mode=fieldPresetLabel(item.production);
    button.append(node("small",(mode?mode+" · ":"")+range+" · "+Math.round(duration)+" 秒 · "+item.segments.length+" 段"+(item.export?" · 已导出":""),"clip-card-meta"));
    if(item.reason&&item.reason!=="实拍成片 · "+mode)button.append(node("small",item.reason,"clip-card-reason"));
    button.setAttribute("aria-pressed",String(item.id===clipId));
    button.onclick=()=>{
      if(busy)return;
      openClip(item);
      for(const choice of box.querySelectorAll(".choice")){
        choice.classList.toggle("current",choice===button);
        choice.setAttribute("aria-pressed",String(choice===button));
      }
    };
    card.append(check,button);box.append(card);
  }
  requestAnimationFrame(()=>{
    const current=box.querySelector(".current");
    if(!current||!box.clientHeight)return;
    const view=box.getBoundingClientRect(), card=current.closest(".clip-card").getBoundingClientRect();
    if(card.top<view.top)box.scrollTop+=card.top-view.top;
    if(card.bottom>view.bottom)box.scrollTop+=card.bottom-view.bottom;
  });
}
function setClipOutput(id){
  const url=id?path("/export/"+id+"/short.mp4"):"";
  const reviewKey=id?p.id+":"+id:"";
  if(clipReviewExport!==reviewKey){
    stopClipReviewWindow();
    clipReviewExport=reviewKey;
    $("clipOutputReview").open=false;
  }
  setPlayer($("clipOutput"),url);
  $("clipEmptyPreview").hidden=!!id;
  $("clipPlayOutput").hidden=!id;
  $("clipDownload").hidden=!id;
  if(id)$("clipDownload").href=url+"?download=true";
  $("clipDownloadSrt").hidden=!id;
  if(id)$("clipDownloadSrt").href=path("/export/"+id+"/captions.srt")+"?download=true";
  else $("clipDownloadSrt").removeAttribute("href");
  const steps=$("compositionSteps");
  const exported=p.exports.find(v=>v.id===id);
  $("clipReveal").dataset.exportId=exported?.id||"";
  paintClipReveal();
  $("clipDownloadLanguages").replaceChildren(...exportSubtitleTracks(exported).map(([name,label])=>
    exportDownloadLink(path("/export/"+id+"/"),name,label)));
  const timeline=$("clipDownloadTimeline");
  timeline.hidden=exported?.timeline_filename!=="timeline.json";
  if(timeline.hidden)timeline.removeAttribute("href");
  else timeline.href=path("/export/"+id+"/timeline.json")+"?download=true";
  const segments=exported?.composition||[];
  const labels={track:"人物近景",action:"动作取景",chart:"完整图表",screen:"主画面＋讲解者",split:"双人分屏",general:"横向全景",property:"房间全景",vertical:"竖屏原构图",fact:"数字重点＋人物"};
  $("compositionReport").hidden=!segments.length;
  steps.replaceChildren();
  for(const s of segments){
    const jump=node("button",clipStamp(s.start)+" · "+(labels[s.mode]||s.mode));
    jump.title=s.start+"–"+s.end+" 秒";
    jump.onclick=()=>jumpToReviewedMoment($("clipOutput"),s.start);
    steps.append(jump);
  }
  paintOutputReview(exported);
}
function clipReviewStamp(seconds){
  const ticks=Math.round(seconds*10);
  return clipStamp(ticks/10)+(ticks%10?"."+ticks%10:"");
}
function reviewSpan(start,end,duration){
  if(!Number.isFinite(start)||!Number.isFinite(end)||start<0||start>=end)return null;
  const stop=Number.isFinite(duration)?Math.min(duration,end):end;
  return stop>start?{start,end:stop}:null;
}
function reviewButton(text,action,type=""){
  const button=node("button",text,type);
  button.type="button";
  button.onclick=action;
  return button;
}
function jumpToReviewedMoment(player,time){
  stopClipReviewWindow();
  $("clipOutput").pause();
  if(player===$("clipOriginal")){
    seekClip(time);
    paintTranscript(time);
  }else{
    clipEnd=null;
    remainingPreview=[];
    $("clipOriginal").pause();
    player.currentTime=time;
  }
  player.focus({preventScroll:true});
  player.scrollIntoView({block:"nearest"});
}
function stopClipReviewWindow(){
  clipReviewEnd=null;
  if(clipReviewFrame!==null){
    $("clipOutput").cancelVideoFrameCallback?.(clipReviewFrame);
    clipReviewFrame=null;
  }
}
function checkClipReviewWindow(time){
  if(clipReviewEnd===null||time<clipReviewEnd)return;
  const v=$("clipOutput"), end=Math.min(clipReviewEnd,v.duration||Infinity);
  stopClipReviewWindow();
  v.pause();
  v.currentTime=end;
}
function watchClipReviewFrame(_,frame){
  clipReviewFrame=null;
  checkClipReviewWindow(frame.mediaTime);
  const player=$("clipOutput");
  if(clipReviewEnd!==null&&!player.paused){
    clipReviewFrame=player.requestVideoFrameCallback(watchClipReviewFrame);
  }
}
async function playClipReviewWindow(span){
  const player=$("clipOutput");
  jumpToReviewedMoment(player,span.start);
  clipReviewEnd=span.end;
  try{
    await player.play();
    if(clipReviewEnd!==null&&player.requestVideoFrameCallback){
      clipReviewFrame=player.requestVideoFrameCallback(watchClipReviewFrame);
    }
  }catch(error){
    stopClipReviewWindow();
    throw error;
  }
}
$("clipOutput").addEventListener("timeupdate",()=>checkClipReviewWindow($("clipOutput").currentTime));
$("clipOutput").addEventListener("pause",()=>{
  if($("clipOutput").paused)stopClipReviewWindow();
});
$("clipOutput").addEventListener("ended",stopClipReviewWindow);
$("clipReviewPhone").onclick=()=>{
  const button=$("clipReviewPhone"), enabled=button.getAttribute("aria-pressed")!=="true";
  button.setAttribute("aria-pressed",String(enabled));
  $("clipProgram").closest(".clip-monitors").classList.toggle("clip-phone-preview",enabled);
  $("clipOutput").scrollIntoView({block:"nearest"});
};
function paintOutputReview(exported){
  const panel=$("clipOutputReview"), report=exported?.editorial_review;
  panel.hidden=!exported;
  if(!exported)return;
  const duration=report?.duration??exported.duration;
  const opening=report?.windows?.opening, ending=report?.windows?.ending;
  const head=reviewSpan(opening?.start,opening?.end,duration)||reviewSpan(0,Math.min(5,duration),duration);
  const tail=reviewSpan(ending?.start,ending?.end,duration)||reviewSpan(Math.max(0,duration-5),duration,duration);
  const first=$("clipReviewOpening"), last=$("clipReviewEnding");
  first.hidden=!head;
  last.hidden=!tail||(head?.start===tail.start&&head?.end===tail.end);
  first.textContent=duration<=5?"播放全片":"播放前 5 秒";
  first.onclick=()=>run(()=>playClipReviewWindow(head));
  last.onclick=()=>run(()=>playClipReviewWindow(tail));

  const evidence=$("clipReviewPairs");
  evidence.replaceChildren();
  for(const point of report?.evidence||[]){
    const out=reviewSpan(point.output_start,point.output_end,duration);
    const source=p.source;
    const original=source&&source.file===report.source?reviewSpan(point.source_start,point.source_end,source.duration):null;
    if(!out||typeof point.label!=="string"||!point.label.trim())continue;
    const item=node("li",undefined,"clip-review-pair");
    item.append(node("b",point.label));
    if(point.quote&&point.quote!==point.label)item.append(node("p",point.quote));
    const links=node("div",undefined,"clip-review-pair-actions");
    if(original){
      const toSource=reviewButton("原片 "+clipReviewStamp(original.start),()=>jumpToReviewedMoment($("clipOriginal"),original.start));
      toSource.title=losslessRange(original.start,original.end);
      links.append(toSource);
    }
    const toOutput=reviewButton("成片 "+clipReviewStamp(out.start),()=>jumpToReviewedMoment($("clipOutput"),out.start));
    toOutput.title=losslessRange(out.start,out.end);
    links.append(toOutput);
    item.append(links);
    evidence.append(item);
  }
  $("clipReviewEvidence").hidden=!evidence.childElementCount;

  const issues=$("clipReviewSteps"), notes=new Map();
  issues.replaceChildren();
  for(const flag of [...(report?.flags||[]),...(exported.review||[]).map(point=>({
    at:point.start,message:point.text,severity:point.risk?"review":"info",
  }))]){
    if(typeof flag.message!=="string"||!flag.message.trim())continue;
    const at=Number.isFinite(flag.at)&&flag.at>=0&&flag.at<duration?flag.at:null;
    const key=`${at}:${flag.message}`;
    if(!notes.has(key)||flag.severity==="review")notes.set(key,{...flag,at});
  }
  const count=[...notes.values()].filter(flag=>flag.severity==="review").length;
  for(const mark of notes.values()){
    const risk=mark.severity==="review", item=node("li",undefined,risk?"clip-review-risk":"");
    item.append(node("span",risk?"待复核":"提醒","clip-review-kind"));
    if(mark.at!==null){
      item.append(reviewButton(clipReviewStamp(mark.at)+" · "+mark.message,
        ()=>jumpToReviewedMoment($("clipOutput"),mark.at)));
    }else item.append(node("span",mark.message));
    issues.append(item);
  }
  $("clipReviewIssueGroup").hidden=!issues.childElementCount;
  const countLabel=$("clipReviewCount");
  countLabel.textContent=count+" 处待复核";
  countLabel.hidden=!count;
}
function paintClipReveal(){
  const button=$("clipReveal");
  bindExportReveal(button,p?.exports.find(item=>item.id===button.dataset.exportId));
}
bind("clipPlayOutput",async()=>{
  const video=$("clipOutput");
  if(video.hidden)return;
  stopClipReviewWindow();
  $("clipOriginal").pause();
  video.scrollIntoView({block:"nearest"});
  await video.play();
});
function openClip(item){
  clipId=item.id||"";clipEdits={...item.edits};clipLineKey="";
  clipUndoStack=[];clipFacts=(item.facts||[]).map(f=>({...f}));seamResults=null;seamPlan="";
  $("clipUndo").disabled=true;
  $("clipEditLine").hidden=true;
  $("clipEditor").hidden=false;
  $("clipPlay").disabled=false;
  $("clipPlayAll").disabled=false;
  $("clipPlayAll").textContent=isCompleteClip(item)?"预览完整剪辑":
    fieldPresetLabel(item.production)?"预览完整方案":"预览所选候选";
  paintClipWorkflow(item.export?"export":"review");
  for(const k of ["Title","Hook","Layout","Caption","Placement"]){
    const prop=k.toLowerCase();$("clip"+k).value=item[prop]??clipDefault[prop];
  }
  $("clipSubtitleMode").value=item.subtitle_mode==="source"?"source":"bilingual";
  $("clipActiveTitle").textContent=$("clipTitle").value;
  paintCompleteClipPlan(item);
  paintClipFieldPlan(item.production);
  paintClipEvidence(item.evidence);
  clipSegment=0;
  paintSegments(item.segments);
  paintFacts();
  clipTime=item.segments[0].start;
  seekClip(clipTime);
  paintTranscript(clipTime);
  setClipOutput(item.export);
}
function paintCompleteClipPlan(item){
  const plan=item.complete;
  const panel=$("clipCompletePlan");
  panel.hidden=!plan;
  if(!plan)return;
  $("clipCompletePlanTitle").textContent=plan.complete===true?completeScope(plan.scope)+"提纲":"待复核提纲";
  const budget=$("clipCompletePlanBudget");
  const exported=p.exports.find(record=>record.id===item.export);
  const duration=exported?.duration??item.segments.reduce((total,part)=>total+part.end-part.start,0);
  budget.hidden=!Number.isFinite(plan.budget);
  budget.textContent="实际 "+duration.toFixed(1)+" 秒 · 上限 "+plan.budget+" 秒";
  const chapters=$("clipCompleteChapters");
  chapters.replaceChildren();
  const rendered=exported?.chapter_progress?.filter(chapter=>Number.isFinite(chapter.end))||[];
  const isOutput=rendered.length>0;
  chapters.setAttribute("aria-label",isOutput?"主题与成片时间":"章节与原片时间");
  for(const chapter of isOutput?rendered:plan.chapters||[]){
    if(typeof chapter?.label!=="string"||!chapter.label.trim()||!Number.isFinite(chapter.start)||
        !Number.isFinite(chapter.end)||chapter.start<0||chapter.start>=chapter.end||
        chapter.start>=(isOutput?duration:p.source.duration))continue;
    const row=node("li");
    const button=reviewButton(losslessRange(chapter.start,chapter.end)+" · "+chapter.label,()=>{
      if(isOutput)jumpToReviewedMoment($("clipOutput"),chapter.start);
      else{seekClip(chapter.start);paintTranscript(chapter.start);}
    });
    row.append(button);
    chapters.append(row);
  }
  for(const [id,strings] of [["clipCompleteTakeaways",plan.takeaways],["clipCompleteWarnings",plan.warnings]]){
    const list=$(id);
    list.replaceChildren(...(strings||[]).filter(text=>typeof text==="string"&&text.trim()).map(text=>node("li",text)));
    list.hidden=!list.childElementCount;
  }
  $("clipCompleteTakeawaysTitle").hidden=$("clipCompleteTakeaways").hidden;
}
function paintClipFieldPlan(plan){
  const panel=$("clipFieldPlan"),chapters=$("clipFieldChapters"),warnings=$("clipFieldWarnings");
  const preset=fieldPresetLabel(plan);
  panel.hidden=!preset;
  if(panel.hidden)return;
  const details=[preset];
  if(Number.isFinite(plan.retained_duration))details.push("方案保留 "+plan.retained_duration.toFixed(1)+" 秒");
  if(Number.isFinite(plan.source_duration))details.push("原片 "+plan.source_duration.toFixed(1)+" 秒");
  $("clipFieldPlanMeta").textContent=details.join(" · ");
  chapters.replaceChildren();
  for(const chapter of plan.chapters||[]){
    if(!chapter?.label||!Number.isFinite(chapter.start)||!Number.isFinite(chapter.end)||
        chapter.start<0||chapter.start>=chapter.end||chapter.start>=p.source.duration)continue;
    const row=node("li");
    const button=node("button",clipStamp(chapter.start)+" · "+chapter.label);
    button.type="button";
    button.title=losslessRange(chapter.start,chapter.end);
    button.onclick=()=>{seekClip(chapter.start);paintTranscript(chapter.start);};
    row.append(button);
    chapters.append(row);
  }
  warnings.replaceChildren();
  for(const warning of plan.warnings||[]){
    if(typeof warning==="string"&&warning.trim())warnings.append(node("li",warning));
  }
  warnings.hidden=!warnings.children.length;
}
function paintClipEvidence(evidence){
  const detail=$("clipEvidence"),list=$("clipEvidenceItems");
  list.replaceChildren();
  detail.open=false;
  const items=Array.isArray(evidence)?evidence:[];
  for(const item of items.slice(0,6)){
    if(!item||!Number.isFinite(item.start)||item.start<0||item.start>=p.source.duration||
        typeof item.quote!=="string"||!item.quote.trim())continue;
    const row=node("li");
    const button=node("button",clipStamp(item.start)+" · "+item.quote);
    button.type="button";
    button.onclick=()=>{seekClip(item.start);paintTranscript(item.start);};
    row.append(button);
    list.append(row);
  }
  detail.hidden=!list.children.length;
}
function seekClip(time){
  const v=$("clipOriginal");clipEnd=null;remainingPreview=[];v.pause();v.currentTime=time;
  paintSourceCaptions();
}
function takeSegments(){
  return [...$("clipSegments").children].map(el=>({
    ...JSON.parse(el.dataset.segment),
    start:Number(el.querySelector(".s-start").value),end:Number(el.querySelector(".s-end").value)
  }));
}
function losslessTime(seconds){
  const ms=Math.round(seconds*1000);
  const whole=Math.floor(ms/1000);
  const clock=[Math.floor(whole/3600),Math.floor(whole/60)%60,whole%60]
    .map(value=>String(value).padStart(2,"0")).join(":");
  return clock+"."+String(ms%1000).padStart(3,"0");
}
function losslessRange(start,end){
  return losslessTime(start)+" – "+losslessTime(end);
}
function currentLosslessSegment(){
  const row=$("clipSegments").children[clipSegment];
  if(!p?.source||!row)return null;
  const start=row.querySelector(".s-start").valueAsNumber;
  const end=row.querySelector(".s-end").valueAsNumber;
  if(!Number.isFinite(start)||!Number.isFinite(end)||start<0||end<=start||end>p.source.duration+.001)return null;
  return {project:p.id,clip:clipId,index:clipSegment,source:p.source.file,start,end};
}
function sameLosslessSegment(scope){
  if(tab!=="clips")return false;
  const active=currentLosslessSegment();
  return !!active&&Object.keys(scope).every(key=>scope[key]===active[key]);
}
function losslessFormat(filename){
  return typeof filename==="string"&&/^[^\\/\u0000-\u001f<>:]{1,150}\.(mp4|mkv)$/i.test(filename)
    ?filename.slice(-3).toUpperCase():"";
}
function setLosslessLink(id,project,record){
  const link=$(id);
  const valid=record&&typeof record.id==="string"&&record.id.length>0&&losslessFormat(record.filename);
  link.hidden=!valid;
  if(!valid){link.removeAttribute("href");return;}
  link.href="/api/p/"+encodeURIComponent(project)+"/export/"+encodeURIComponent(record.id)+"/"+
    encodeURIComponent(record.filename)+"?download=true";
  link.download=record.filename;
}
function paintLosslessHistory(){
  const previous=p?.source&&(p.lossless_exports||[]).find(record=>
    record.source===p.source.file&&losslessFormat(record.filename)&&
    Number.isFinite(record.actual_start)&&Number.isFinite(record.actual_end));
  setLosslessLink("clipLosslessLast",p?.id,previous);
  setLosslessLink("clipLosslessPrevious",p?.id,previous);
  bindExportReveal($("clipLosslessPreviousReveal"),previous,describeLossless);
  $("clipLosslessHistory").hidden=!previous;
  if(previous)$("clipLosslessHistoryRange").textContent=losslessRange(previous.actual_start,previous.actual_end);
}
function describeLossless(text,error=false){
  const notice=$("clipLosslessState");
  notice.textContent=text;
  notice.dataset.error=String(error);
}
function validLosslessPlan(plan){
  const format=losslessFormat(plan?.filename);
  return !!format&&format===String(plan.extension).slice(1).toUpperCase()&&
    [plan.requested_start,plan.requested_end,plan.actual_start,plan.actual_end].every(Number.isFinite)&&
    plan.requested_end>plan.requested_start&&plan.actual_end>plan.actual_start;
}
function showLosslessResult(result,label){
  $("clipLosslessRangeLabel").textContent=label;
  $("clipLosslessActual").textContent=losslessRange(result.actual_start,result.actual_end);
  $("clipLosslessRangeRow").hidden=false;
  $("clipLosslessFile").textContent=result.filename+" · "+losslessFormat(result.filename);
  $("clipLosslessFileRow").hidden=false;
}
async function openLossless(){
  if(busy||losslessDialog.open)return;
  const scope=currentLosslessSegment();
  if(!scope){msg("请为当前片段填写有效的起止时间。",true);return;}
  const request={scope,plan:null};
  losslessRequest=request;
  $("clipLosslessTitle").textContent="无损截取第 "+(scope.index+1)+" 段";
  $("clipLosslessRequested").textContent=losslessRange(scope.start,scope.end);
  for(const id of ["clipLosslessRangeRow","clipLosslessFileRow","clipLosslessTracksRow","clipLosslessConfirm"])$(id).hidden=true;
  setLosslessLink("clipLosslessDownload");
  bindExportReveal($("clipLosslessReveal"),null,describeLossless);
  paintLosslessHistory();
  describeLossless("正在检查原片关键帧…");
  losslessDialog.showModal();
  try{
    const plan=await api("/api/p/"+encodeURIComponent(scope.project)+"/clips/lossless-preview",
      {source:scope.source,start:scope.start,end:scope.end});
    if(losslessRequest!==request||!losslessDialog.open)return;
    if(!sameLosslessSegment(scope))throw Error("原片或时间范围已更改，请关闭后重新检查关键帧。");
    if(!validLosslessPlan(plan))throw Error("无法读取可导出的时间范围。");
    request.plan=plan;
    $("clipLosslessRequested").textContent=losslessRange(plan.requested_start,plan.requested_end);
    showLosslessResult(plan,"关键帧对齐范围");
    const picture=Number.isInteger(plan.width)&&Number.isInteger(plan.height)?"画面 "+plan.width+" × "+plan.height:"画面";
    $("clipLosslessTracks").textContent=picture+" · "+plan.audio_tracks+" 条音轨 · "+plan.subtitle_tracks+" 条字幕轨";
    $("clipLosslessTracksRow").hidden=false;
    $("clipLosslessConfirm").disabled=false;
    $("clipLosslessConfirm").hidden=false;
    describeLossless("确认后按对齐范围截取。");
  }catch(error){
    if(losslessRequest===request&&losslessDialog.open)describeLossless(error.message,true);
  }
}
async function exportLossless(){
  const request=losslessRequest;
  if(busy||!request?.plan)return;
  const {scope,plan}=request;
  const confirm=$("clipLosslessConfirm");
  confirm.disabled=true;
  if(!sameLosslessSegment(scope)){describeLossless("原片或时间范围已更改，请关闭后重新检查关键帧。",true);return;}
  describeLossless("正在无损截取…");
  await run(async()=>{
    try{
      const job=await api("/api/p/"+encodeURIComponent(scope.project)+"/clips/lossless-export",{
        source:scope.source,start:scope.start,end:scope.end,
        actual_start:plan.actual_start,actual_end:plan.actual_end,filename:plan.filename
      });
      const result=await watch(job.job);
      if(!result?.id||!validLosslessPlan({...result,extension:"."+result.filename?.slice(-3)})){
        throw Error("无法读取无损导出文件。");
      }
      if(p?.id===scope.project&&p.source?.file===scope.source){
        p.lossless_exports=[{...result,source:scope.source},...(p.lossless_exports||[]).filter(item=>item.id!==result.id)];
        paintLosslessHistory();
      }
      if(losslessRequest===request&&losslessDialog.open&&sameLosslessSegment(scope)){
        showLosslessResult(result,"已导出范围");
        setLosslessLink("clipLosslessDownload",scope.project,result);
        bindExportReveal($("clipLosslessReveal"),result,describeLossless);
        $("clipLosslessHistory").hidden=true;
        confirm.hidden=true;
        describeLossless("无损片段已导出。");
        $("clipLosslessDownload").focus();
        msg("");
      }else msg("无损片段已导出。可从原片素材旁下载。");
    }catch(error){
      if(losslessRequest!==request||!losslessDialog.open)throw error;
      if(error.status===402){losslessDialog.close();throw error;}
      describeLossless(error.message,true);
      confirm.disabled=error.status===409||!sameLosslessSegment(scope);
    }
  });
}
$("clipLossless").onclick=openLossless;
$("clipLosslessConfirm").onclick=exportLossless;
$("clipLosslessClose").onclick=()=>losslessDialog.close();
losslessDialog.addEventListener("close",()=>{if(!losslessDialog.open)losslessRequest=null;});
function checkpoint(){
  clipUndoStack.push({segments:takeSegments(),facts:clipFacts.map(f=>({...f})),selected:clipSegment});
  if(clipUndoStack.length>25)clipUndoStack.shift();
  $("clipUndo").disabled=false;
}
function clearSeams(){
  seamResults=null;seamPlan="";$("clipSeamList").hidden=true;
}
function selectClipSegment(index,fromMap){
  const segments=takeSegments();
  clipSegment=index;
  paintSegments(segments);
  $(fromMap?"clipSegmentMap":"clipSegments").children[index].querySelector("button").focus({preventScroll:true});
  seekClip(segments[index].start);
  paintTranscript(segments[index].start);
}
function paintClipSegmentMap(segments){
  const map=$("clipSegmentMap");
  map.replaceChildren();
  const seconds=segments.reduce((total,segment)=>total+Math.max(0,segment.end-segment.start),0);
  $("clipPlanMeta").textContent=segments.length+" 个片段 · "+seconds.toFixed(1)+" 秒";
  const active=segments[clipSegment];
  $("clipRange").hidden=!active;
  if(active)$("clipRange").textContent="当前段 "+losslessRange(active.start,active.end);
  for(const [i,segment] of segments.entries()){
    const role=clipRoles[segment.role]||"片段 "+(i+1);
    const wrapper=node("div",undefined,"clip-map-cell");
    const button=node("button",role);
    wrapper.style.flexGrow=Math.max(1,segment.end-segment.start);
    button.setAttribute("aria-pressed",String(i===clipSegment));
    button.setAttribute("aria-label",role+"，原片 "+clipStamp(segment.start)+" 至 "+clipStamp(segment.end));
    button.append(node("small",clipStamp(segment.start)));
    button.onclick=()=>selectClipSegment(i,true);
    wrapper.append(button);
    map.append(wrapper);
  }
  paintSelectedClipSubtitleTools(segments);
}
function paintSegments(segments){
  const box=$("clipSegments");box.replaceChildren();
  for(const [i,seg] of segments.entries()){
    const row=node("div",undefined,"clip-segment");
    row.dataset.active=String(i===clipSegment);
    row.dataset.segment=JSON.stringify({role:seg.role||"",note:seg.note||"",locked:!!seg.locked});
    const title=node("div",undefined,"clip-segment-title");
    const pick=node("button",(i+1)+" · "+(clipRoles[seg.role]||"选段"));
    pick.setAttribute("aria-pressed",String(i===clipSegment));
    pick.onclick=()=>selectClipSegment(i,false);
    title.append(pick);
    if(seg.note)title.append(node("small",seg.note));
    row.append(title);
    for(const [prop,label] of [["start","起点（秒）"],["end","终点（秒）"]]){
      const input=field(row,label,"input","s-"+prop,seg[prop],"number");input.min=0;input.step=".001";input.max=p.source.duration;
      input.disabled=!!seg.locked;input.onfocus=()=>{input.dataset.previous=input.value;};
      input.onchange=()=>{const next=input.value;if(next===input.dataset.previous)return;
        input.value=input.dataset.previous;checkpoint();input.value=next;input.dataset.previous=next;clearSeams();
        paintClipSegmentMap(takeSegments());};
    }
    const tools=node("div",undefined,"clip-segment-actions");
    for(const [delta,label] of [[-1,"上移"],[1,"下移"]]){
      const move=node("button",label);move.disabled=i+delta<0||i+delta>=segments.length;
      move.onclick=()=>{checkpoint();const plan=takeSegments();const [moved]=plan.splice(i,1);plan.splice(i+delta,0,moved);
        clipSegment=i+delta;paintSegments(plan);};tools.append(move);
    }
    const lock=node("button",seg.locked?"解锁时间码":"锁定时间码");
    lock.setAttribute("aria-pressed",String(!!seg.locked));
    lock.onclick=()=>{checkpoint();const next=takeSegments();next[i].locked=!seg.locked;paintSegments(next);};
    const listen=node("button","试听");listen.onclick=()=>run(()=>preview([takeSegments()[i]]));
    const remove=node("button","移除");remove.disabled=segments.length<=1||seg.locked;
    remove.onclick=()=>{checkpoint();const next=takeSegments();next.splice(i,1);clipSegment=Math.min(clipSegment,next.length-1);paintSegments(next);};
    tools.append(lock,listen);
    if(["explain","end"].includes(seg.role)){
      const replace=node("button",seg.role==="end"?"更换收尾":"更换解释段");replace.disabled=!!seg.locked;
      replace.onclick=()=>run(async()=>{
        const draft=clipDraft(),plan=JSON.stringify(draft.segments);
        const alternative=await api(path("/clips/replace-segment"),{...draft,index:i,focus:$("clipFocus").value});
        if(plan!==JSON.stringify(takeSegments()))return;
        checkpoint();draft.segments[i]=alternative;clipSegment=i;paintSegments(draft.segments);
        seekClip(alternative.start);paintTranscript(alternative.start);
        msg("已替换片段。");
      });tools.append(replace);
    }
    tools.append(remove);row.append(tools);box.append(row);
  }
  paintClipSegmentMap(segments);
  if(seamPlan!==JSON.stringify(takeSegments()))clearSeams();
}
function paintFacts(){
  const box=$("clipFacts");box.replaceChildren();
  for(const [i,fact] of clipFacts.entries()){
    const row=node("div",undefined,"clip-fact");
    for(const [key,label,type] of [["label","数字说明","text"],["value","重点数字","text"],["start","起点（原片秒数）","number"],["end","终点（原片秒数）","number"]]){
      const input=field(row,label,"input","",fact[key],type);
      if(type==="number"){input.min=0;input.step=".001";input.max=p.source.duration;}
      else input.maxLength=key==="label"?38:36;
      input.onchange=()=>{checkpoint();fact[key]=type==="number"?Number(input.value):input.value;};
    }
    const source=node("button","定位原片");source.onclick=()=>seekClip(fact.start);
    const drop=node("button","移除标注");drop.onclick=()=>{checkpoint();clipFacts.splice(i,1);paintFacts();};
    row.append(source,drop);box.append(row);
  }
}
function paintTranscript(at){
  const box=$("clipTranscript");
  box.replaceChildren();
  const records=clipRows.filter(r=>r.end>=at-20&&r.start<=at+58);
  if(!records.length)box.append(node("p","附近没有字幕。可手动输入时间。"));
  for(const r of records){
    const line=node("div",undefined,"clip-speech"), k=r.start.toFixed(3);
    const apply=(start,end)=>{
      clipLineKey=k;$("clipLine").value=clipEdits[k]??r.text;$("clipEditLine").hidden=false;
      const row=$("clipSegments").children[clipSegment], mode=$("clipPick").value;
      if(mode!=="preview"&&row){
        const field=row.querySelector(".s-"+mode);
        if(field.disabled)msg("时间码已锁定，请先解锁。");
        else{checkpoint();field.value=Number((mode==="start"?start:end).toFixed(3));clearSeams();paintClipSegmentMap(takeSegments());}
      }
      seekClip(start);
    };
    const mark=node("button",clipStamp(r.start),"clip-timestamp");mark.onclick=()=>apply(r.start,r.end);
    line.append(mark);
    for(const w of r.words?.length?r.words:[r]){
      const b=node("button",w.text);b.onclick=()=>apply(w.start,w.end);line.append(b);
    }
    if(r.translation)line.append(node("small",r.translation,"clip-speech-translation"));
    box.append(line);
  }
}
function clipDraft(){
  const info={id:clipId,source:p.source.file,segments:takeSegments(),edits:clipEdits,facts:clipFacts};
  for(const k of ["Title","Hook","Layout","Caption","Placement"])info[k.toLowerCase()]=$("clip"+k).value;
  if(canTranslateSelectedClip())info.subtitle_mode=$("clipSubtitleMode").value;
  return info;
}
function clipSubtitleDraftScope(){
  const draft=structuredClone(clipDraft());
  return {project:p.id,source:draft.source,id:draft.id,prefix:path(""),draft,key:subtitleDraftKey(draft.segments,draft.edits)};
}
function isClipSubtitleScope(scope,checkText=false){
  return p?.id===scope.project&&p.source?.file===scope.source&&clipId===scope.id&&
    (!checkText||subtitleDraftKey(takeSegments(),clipEdits)===scope.key);
}
async function ensureClipSubtitleDraftSaved(scope,report){
  if(!isClipSubtitleScope(scope,true))return false;
  const saved=p.clips?.items?.find(item=>item.id===scope.id);
  if(saved&&subtitleDraftKey(saved.segments,saved.edits||{})===scope.key)return true;
  report("正在保存当前剪辑范围…");
  const updated=await api(scope.prefix+"/clips/save",scope.draft);
  if(!isClipSubtitleScope(scope))return false;
  if(!updated?.id)throw Error("未能保存当前短片。");
  scope.id=updated.id;clipId=updated.id;
  p.clips??={method:"手动选段",items:[]};
  if(saved)p.clips.items=p.clips.items.map(item=>item.id===scope.id?updated:item);
  else p.clips.items.push(updated);
  paintClipList();
  return isClipSubtitleScope(scope,true);
}
function authorClip(){
  return api(path("/clips/save"),clipDraft());
}
async function batch(ids){
  await trackClipTask("export","正在导出 MP4…",async report=>{
    const job=await api(path("/clips/render"),{ids});
    const result=await watch(job.job,report);
    const exports=Array.isArray(result)?result:[];
    const current=exports.find(item=>item.clip===clipId)||exports[0];
    if(current?.clip)clipId=current.clip;
    if(current?.id)selected=current.id;
    await refresh();
    paintClipTask("MP4 已导出，可在本页播放或下载。"+subtitleExportNotice(exports)+skippedExplanationNotice(exports),"done");
  });
}
function subtitleExportNotice(exports){
  const count=exports.reduce((total,item)=>total+(item.subtitle_coverage?.fallback_cues||0),0);
  return count?"有 "+count+" 句保留原文，可在待复核项定位。":"";
}
function paintClipExportProgress(label,progress){
  const box=$("clipExportProgress"),meter=$("clipExportMeter"),stage=$("clipExportStage");
  const text=(typeof progress?.label==="string"&&progress.label.trim()?progress.label:label).replace(/^1\/1 · /,"");
  if(stage.textContent!==text)stage.textContent=text;
  if(Number.isFinite(progress?.current)&&Number.isFinite(progress?.total)&&progress.current>=0&&progress.total>0){
    const next=Math.max(Number(meter.getAttribute("aria-valuenow")),Math.min(99,Math.floor(100*progress.current/progress.total)));
    if(meter.getAttribute("aria-valuenow")!==String(next)){
      meter.setAttribute("aria-valuenow",String(next));
      $("clipExportPercent").textContent=next+"%";
      $("clipExportFill").style.width=next+"%";
    }
  }
  box.hidden=false;
}
async function trackClipTask(step,label,work,button={generate:$("clipFind"),export:$("clipRender")}[step],activeLabel=""){
  const previous=$("clips").querySelector('[aria-current="step"]')?.dataset.clipStep;
  const original=button?.textContent;
  if(button)button.textContent=activeLabel||(step==="generate"?"正在生成…":"正在导出…");
  const exporting=step==="export";
  if(exporting){
    $("clipExportMeter").removeAttribute("aria-valuenow");
    $("clipExportPercent").textContent="处理中";
    $("clipExportFill").style.width="0";
    paintClipTask("");
    paintClipExportProgress(label);
  }else paintClipTask(label);
  paintClipWorkflow(step);
  try{return await work(exporting?paintClipExportProgress:progress=>paintClipTask(progress));}
  catch(e){
    paintClipWorkflow(previous||step);paintClipTask(e.message,"error");
    throw e;
  }
  finally{if(button)button.textContent=original;if(exporting)$("clipExportProgress").hidden=true;}
}
async function importProject(title){
  if(p.source || p.shots.length || p.direction || p.presenter){
    const next=await api("/api/projects",{title:title.slice(0,85)});await list(next.id);
  }
}
function finishClipImport(){
  const next={complete:"clipCompleteGenerate",candidate:"clipFind",field:"clipFieldGenerate"};
  paintClipTask("素材已导入。","done");
  $(next[clipTool]).focus();
}
function paintYoutubeImportProgress(label,progress){
  const stage=$("clipImportStage"),meter=$("clipImportMeter"),percent=$("clipImportPercent");
  if(stage.textContent!==label)stage.textContent=label;
  if(Number.isFinite(progress?.current)&&Number.isFinite(progress?.total)&&progress.total>0){
    meter.value=Math.round(100*progress.current/progress.total);
    percent.textContent=meter.value+"%";
  }else{
    meter.removeAttribute("value");
    percent.textContent="";
  }
}
$("clipLocal").onsubmit=e=>{
  e.preventDefault();run(()=>trackClipTask("import","正在读取素材…",async report=>{
    const data=new FormData(e.target);
    for(const key of ["subtitle","subtitle_translation"]){
      if(!data.get(key)?.size)data.delete(key);
    }
    if(data.has("subtitle_translation")&&!data.has("subtitle"))throw Error("导入译文 SRT 时，请同时选择原片字幕。");
    await importProject(data.get("video").name);
    data.set("analyze_visual","false");
    const j=await api(path("/source"),data);await watch(j.job,report);e.target.reset();await refresh();
    finishClipImport();
  }));
};
$("clipLink").onsubmit=e=>{
  e.preventDefault();run(()=>trackClipTask("import","正在读取 YouTube 链接…",async()=>{
    const panel=$("clipImportProgress"),button=e.target.querySelector('button[type="submit"],button:not([type])');
    button.disabled=true;
    panel.hidden=false;
    paintClipTask("");
    paintYoutubeImportProgress("正在读取 YouTube 链接…");
    try{
      const url=new FormData(e.target).get("url");
      await importProject("YouTube 原声剪辑");
      const j=await api(path("/youtube-source"),{url});
      await watch(j.job,paintYoutubeImportProgress);
      e.target.reset();await refresh();
      finishClipImport();
    }finally{
      panel.hidden=true;
      button.disabled=false;
    }
  }));
};
const clipImportArea=$("clipImport");
clipImportArea.addEventListener("dragover",event=>{
  if(!event.dataTransfer.types.includes("Files"))return;
  event.preventDefault();
  event.dataTransfer.dropEffect=busy?"none":"copy";
  if(!busy)clipImportArea.dataset.dragging="true";
});
clipImportArea.addEventListener("dragleave",event=>{
  if(!clipImportArea.contains(event.relatedTarget))delete clipImportArea.dataset.dragging;
});
clipImportArea.addEventListener("drop",event=>{
  if(!event.dataTransfer.types.includes("Files"))return;
  event.preventDefault();delete clipImportArea.dataset.dragging;
  if(busy)return;
  const files=[...event.dataTransfer.files];
  const videos=files.filter(file=>file.type.startsWith("video/")||/\.(mp4|mkv|mov|webm|m4v|avi|ts|mts|m2ts|mpg|mpeg|wmv)$/i.test(file.name));
  const subtitles=files.filter(file=>/\.srt$/i.test(file.name));
  if(videos.length!==1||subtitles.length>2){paintClipTask("请拖入一条视频和最多两份 SRT 字幕。","error");return;}
  clipImportMode="local";showClipImport(true);
  const form=$("clipLocal"), video=new DataTransfer();
  video.items.add(videos[0]);form.elements.video.files=video.files;
  for(const [index,key] of ["subtitle","subtitle_translation"].entries()){
    const input=form.elements[key];
    input.value="";
    if(subtitles[index]){
      const subtitle=new DataTransfer();
      subtitle.items.add(subtitles[index]);
      input.files=subtitle.files;
    }
  }
  const instruction=subtitles.length===2?"请核对原片字幕和译文字幕，再导入。":"点击「导入本地视频」继续。";
  paintClipTask("已选择 "+videos[0].name+"。"+instruction,"done");
  form.querySelector("button").focus();
});
$("clipLine").oninput=()=>{
  if(!clipLineKey)return;
  clipEdits[clipLineKey]=$("clipLine").value;
  paintSelectedClipSubtitleTools();
};
$("clipTitle").oninput=()=>$("clipActiveTitle").textContent=$("clipTitle").value;
$("clipSubtitleMode").onchange=()=>paintSelectedClipSubtitleTools();
$("clipSubtitleModelSetup").onclick=openClipModelSettings;
function advancePreview(){
  const v=$("clipOriginal");
  const next=remainingPreview.shift();
  clipEnd=next?.end??null;
  if(next){
    v.currentTime=next.start;
    v.play().catch(e=>msg(e.message,true));
  }else v.pause();
}
$("clipOriginal").ontimeupdate=()=>{
  const v=$("clipOriginal");
  $("clipSourceTime").textContent=clipStamp(v.currentTime);
  paintSourceCaptions();
  if(clipEnd!==null&&!v.seeking&&!v.paused&&v.currentTime>=clipEnd)advancePreview();
};
$("clipOriginal").onended=()=>{if(clipEnd!==null)advancePreview();};
async function translateClipSubtitles(selected=false){
  const project=p.id,source=p.source.file,prefix=path("");
  const fromSecond=$("clipOriginal").currentTime;
  const scope=selected?clipSubtitleDraftScope():null;
  const isCurrent=()=>scope?isClipSubtitleScope(scope):p?.id===project&&p.source?.file===source;
  const isSameText=()=>!scope||isClipSubtitleScope(scope,true);
  let reading=false,showProgress=true,lastProgress="",nextUpdate=0,started=false;
  async function updateRows(progress=false){
    const updated=await api(prefix);
    if(!isCurrent()||updated.source?.file!==source||(progress&&!showProgress))return;
    if(selected){
      p.clips=updated.clips;
      paintSelectedClipSubtitleTools();
    }else{
      p.rows=updated.rows;
      updateClipRows();
      if(!$("clipEditor").hidden&&!$("clipTranscriptPanel").hidden)paintTranscript($("clipOriginal").currentTime);
    }
  }
  if(selected){
    clipSubtitleWorking=true;
    paintSelectedClipSubtitleTools();
  }
  try{
    await loadClipModels();
    if(!isCurrent())return;
    if(selected&&clipModelCatalog.clip_subtitle_translation!==true)throw Error("当前短剪版本不支持按短片补译。");
    if(!isSameText())throw Error("剪辑范围或原文已改动，请重新确认补译。");
    const consent=$(selected?"clipTranslateCurrentConsent":"clipTranslateConsent");
    if(!clipModelCatalog.subtitle_offline_available&&!activeClipModel){
      throw Error("本机离线补译暂不可用。可以导入译文 SRT，或先按原文生成成片。");
    }
    const model=clipModelCatalog.subtitle_offline_available
      ? {provider:"offline"}
      : clipModelRequest(activeClipModel,consent,subtitleLocalAvailable());
    if(model.allow_remote)consent.checked=false;
    const payload={model,from_second:fromSecond};
    if(selected){
      if(!await ensureClipSubtitleDraftSaved(scope,paintClipTask)){
        if(isCurrent())throw Error("剪辑范围或原文已改动，请重新确认补译。");
        return;
      }
      Object.assign(payload,{clip_id:scope.id,source});
    }
    paintClipTask(selected?"正在准备本条短片的译文…":"正在准备原片中英字幕翻译…");
    const job=await api(prefix+"/subtitle-translation",payload);
    started=true;
    const result=await watch(job.job,label=>{
      if(!isCurrent())return;
      paintClipTask(label);
      if(!reading&&label!==lastProgress&&Date.now()>=nextUpdate&&/正在翻译字幕 [1-9]\d*\s*\/\s*\d+/.test(label)){
        lastProgress=label;
        nextUpdate=Date.now()+3000;
        reading=true;
        updateRows(true).catch(()=>{}).finally(()=>{reading=false;});
      }
    });
    showProgress=false;
    await updateRows();
    if(!isCurrent())return;
    if(selected){
      const remaining=result?.remaining;
      const message=!isSameText()?"已处理启动时的范围。当前范围已改动，请重新核对译文。":
        remaining>0?"已补译 "+result.translated+" 条，还有 "+remaining+" 条待补。":
        result?.translated?"本条短片译文已补齐，可以导出。":"本次没有需要补译的字幕。";
      paintClipTask(message,"done");
    }else paintClipTask(result?.translated?"原片双语字幕已生成，可播放预览。":"原片没有需要补译的字幕。","done");
  }catch(error){
    showProgress=false;
    if(!isCurrent())return;
    paintClipTask(error.message,"error");
    if(started)await updateRows().catch(()=>{});
    throw error;
  }finally{
    if(selected){clipSubtitleWorking=false;paintSelectedClipSubtitleTools();}
  }
}
bind("clipTranslate",translateClipSubtitles);
bind("clipTranslateCurrent",()=>translateClipSubtitles(true));
function subtitleReviewState(message,error=false){
  const state=$("clipSubtitleReviewState");
  state.textContent=message;state.hidden=!message;state.dataset.error=String(error);
}
function closeClipSubtitleReview(discard=false){
  if(discard)clipSubtitleReview=null;
  $("clipSubtitleReview").hidden=true;
  const opener=$("clipSubtitleReviewOpen");
  opener.setAttribute("aria-expanded","false");opener.textContent="校对译文";
}
function subtitleReviewCue(){
  return clipSubtitleReview?.cues[$("clipSubtitleReviewCue").selectedIndex];
}
function paintSubtitleReviewCue(usePrevious=false){
  const cue=subtitleReviewCue();
  if(!cue)return;
  const language=$("clipSubtitleReviewLang");
  const previous=usePrevious?language.value:"";
  const targets=["zh","en"].filter(value=>value!==cue.source_language);
  language.replaceChildren(...targets.map(value=>new Option(value==="zh"?"中文":"英语",value)));
  if(targets.includes(previous))language.value=previous;
  $("clipSubtitleReviewTime").textContent="片中 "+losslessRange(cue.start,cue.end);
  $("clipSubtitleReviewText").textContent=cue.text;
  const key=cue.key+":"+language.value;
  $("clipSubtitleReviewValue").value=clipSubtitleReview.drafts.get(key)??cue.subtitle_tracks?.[language.value]??"";
  $("clipSubtitleReviewListen").disabled=!Number.isFinite(cue.source_start)||!Number.isFinite(cue.source_end);
  subtitleReviewState("");
}
function subtitleReviewPath(scope){return scope.prefix+"/clips/"+encodeURIComponent(scope.id)+"/subtitle-cues";}
async function openClipSubtitleReview(){
  if(!canTranslateSelectedClip())return;
  const scope=clipSubtitleDraftScope();
  const drafts=clipSubtitleReview&&isClipSubtitleScope(clipSubtitleReview.scope,true)?clipSubtitleReview.drafts:new Map();
  const review={scope,cues:[],drafts};
  clipSubtitleReview=review;
  $("clipSubtitleReview").hidden=false;
  $("clipSubtitleReviewForm").hidden=true;
  const opener=$("clipSubtitleReviewOpen");
  opener.textContent="收起校对";opener.setAttribute("aria-expanded","true");
  subtitleReviewState("正在读取这条短片的字幕…");
  try{
    if(!await ensureClipSubtitleDraftSaved(scope,subtitleReviewState)||clipSubtitleReview!==review||$("clipSubtitleReview").hidden)return;
    const result=await api(subtitleReviewPath(scope));
    if(clipSubtitleReview!==review||$("clipSubtitleReview").hidden||!isClipSubtitleScope(scope,true))return;
    if(result.source!==scope.source)throw Error("原片已变更，请重新打开校对。");
    review.cues=result.cues;
    const select=$("clipSubtitleReviewCue");select.replaceChildren();
    for(const [index,cue] of review.cues.entries()){
      option(select,clipStamp(cue.start)+" · "+cue.text.slice(0,52),String(index));
    }
    if(!review.cues.length){subtitleReviewState("这条短片没有可校对的中英字幕。");return;}
    $("clipSubtitleReviewForm").hidden=false;
    paintSubtitleReviewCue();select.focus({preventScroll:true});
  }catch(error){
    if(clipSubtitleReview!==review)return;
    subtitleReviewState(error.status===404&&error.message==="Not Found"?"此版本暂不支持译文校对。":error.message,true);
  }
}
async function saveClipSubtitleReview(){
  const review=clipSubtitleReview,cue=subtitleReviewCue();
  if(!review||!cue)return;
  const scope=review.scope,value=$("clipSubtitleReviewValue"),save=$("clipSubtitleReviewSave");
  const translation=value.value.trim();
  const lang=$("clipSubtitleReviewLang").value;
  if(!translation){subtitleReviewState("请填写译文。",true);value.focus();return;}
  if(!isClipSubtitleScope(scope,true)){closeClipSubtitleReview(true);return;}
  const selection=$("clipSubtitleReviewCue");
  save.disabled=selection.disabled=value.disabled=true;
  subtitleReviewState("正在保存译文…");
  try{
    const result=await api(subtitleReviewPath(scope),{source:scope.source,key:cue.key,translation,lang});
    if(clipSubtitleReview!==review||!isClipSubtitleScope(scope,true))return;
    if(result.cue?.key!==cue.key)throw Error("译文无法与当前原句对应，请重新打开校对。");
    for(const saved of review.cues)if(saved.key===cue.key)saved.subtitle_tracks=result.cue.subtitle_tracks;
    review.drafts.delete(cue.key+":"+lang);
    const clip=p.clips?.items?.find(item=>item.id===scope.id);
    if(clip)clip.subtitle_coverage=result.coverage;
    paintSelectedClipSubtitleTools();
    paintSubtitleReviewCue(true);
    subtitleReviewState("译文已保存。再次导出即可使用。");
  }catch(error){
    if(clipSubtitleReview===review)subtitleReviewState(error.message,true);
  }finally{save.disabled=selection.disabled=value.disabled=false;}
}
$("clipSubtitleReviewOpen").onclick=()=>{
  if(!$("clipSubtitleReview").hidden)closeClipSubtitleReview();else run(openClipSubtitleReview);
};
$("clipSubtitleReviewCue").onchange=()=>paintSubtitleReviewCue();
$("clipSubtitleReviewLang").onchange=()=>paintSubtitleReviewCue(true);
$("clipSubtitleReviewValue").oninput=event=>{
  const cue=subtitleReviewCue();
  if(cue)clipSubtitleReview.drafts.set(cue.key+":"+$("clipSubtitleReviewLang").value,event.target.value);
};
$("clipSubtitleReviewForm").onsubmit=event=>{event.preventDefault();run(saveClipSubtitleReview);};
bind("clipSubtitleReviewListen",()=>{
  const cue=subtitleReviewCue();
  if(cue&&isClipSubtitleScope(clipSubtitleReview.scope,true))return preview([{start:cue.source_start,end:cue.source_end}]);
});
function clipVisualField(kind){
  const role={goal:"目标",action:"动作",result:"结果"}[kind];
  const group=node("fieldset",undefined,"clip-visual-mark");
  group.dataset.kind=kind;
  group.append(node("legend",role));
  const topic=document.createElement("input");
  topic.maxLength=52;topic.required=true;topic.placeholder=kind==="action"?"如：把支架翻到背面":"写明画面中的主题";
  topic.dataset.field="label";
  const labelled=(text,input)=>{const field=node("label",text);field.append(input);return field;};
  const stamp=(which,text)=>{
    const number=document.createElement("input");
    number.type="number";number.min="0";number.step="0.01";number.required=true;number.dataset.field=which;
    const wrapper=node("div",undefined,"clip-visual-time");
    const fromPlayer=node("button","取当前帧");
    fromPlayer.type="button";fromPlayer.setAttribute("aria-label",`使用原片当前时间作为${role}${text}`);
    fromPlayer.onclick=()=>{number.value=$("clipOriginal").currentTime.toFixed(2);};
    wrapper.append(labelled(text+"（秒）",number),fromPlayer);
    return wrapper;
  };
  group.append(labelled("画面主题",topic),stamp("start","起点"),stamp("end","终点"));
  if(kind==="action"){
    const remove=node("button","移除动作");remove.type="button";
    remove.onclick=()=>{
      if($("clipVisualMarks").querySelectorAll('[data-kind="action"]').length>1){group.remove();syncClipVisualMarks();}
    };
    remove.dataset.removeAction="";group.append(remove);
  }
  return group;
}
function syncClipVisualMarks(){
  const enabled=$("clipVisualMarksEnabled").checked;
  const container=$("clipVisualMarks");
  $("clipVisualMarksEditor").hidden=!enabled;
  for(const group of container.children)group.disabled=!enabled;
  const removes=container.querySelectorAll("[data-remove-action]");
  for(const button of removes)button.hidden=removes.length===1;
  $("clipVisualMarksAdd").disabled=!enabled||container.childElementCount>=6;
}
function resetClipVisualMarks(){
  $("clipVisualMarksEnabled").checked=false;
  $("clipVisualMarksSilent").checked=false;
  $("clipVisualMarksDetails").open=false;
  $("clipVisualMarks").replaceChildren(...["goal","action","result"].map(clipVisualField));
  syncClipVisualMarks();
}
$("clipVisualMarksEnabled").onchange=syncClipVisualMarks;
$("clipVisualMarks").addEventListener("invalid",()=>{$("clipVisualMarksDetails").open=true;},true);
$("clipVisualMarksAdd").onclick=()=>{
  const marks=$("clipVisualMarks");
  if(marks.childElementCount<6){marks.insertBefore(clipVisualField("action"),marks.lastElementChild);syncClipVisualMarks();}
};
resetClipVisualMarks();
$("clipCompleteForm").onsubmit=event=>{
  event.preventDefault();
  run(generateCompleteClip);
};
async function generateCompleteClip(){
  if(!p?.source)throw Error("请先导入视频。");
  const project=p.id,source=p.source.file,prefix=path("");
  const isCurrent=()=>p?.id===project&&p.source?.file===source;
  const button=$("clipCompleteGenerate");
  const marked=$("clipVisualMarksEnabled").checked;
  const visualMarks=marked?[...$("clipVisualMarks").children].map(group=>({kind:group.dataset.kind,
    start:group.querySelector('[data-field="start"]').valueAsNumber,end:group.querySelector('[data-field="end"]').valueAsNumber,
    label:group.querySelector('[data-field="label"]').value.trim()})):null;
  const inputs={
    source,maximum:$("clipCompleteMaximum").valueAsNumber,framing:$("clipCompleteFraming").value,
    style:$("clipCompleteStyle").value,subtitle_mode:$("clipCompleteSubtitles").value,
    diagrams:$("clipCompleteDiagrams").checked,focus:$("clipCompleteFocus").value.trim(),
    ...($("clipCompleteMusic").value ? {music:$("clipCompleteMusic").value} : {}),
    ...(marked?{visual_marks:visualMarks,visual_no_dialogue:$("clipVisualMarksSilent").checked}:{}),
  };
  button.disabled=true;
  try{
    await trackClipTask("export",marked?"正在检查镜头标记…":"正在分析原片和字幕…",async report=>{
      let job;
      try{job=await api(prefix+"/clips/complete",inputs);}
      catch(error){
        if(error.status===404&&error.message==="Not Found")throw Error("此版本暂不支持生成完整成片。");
        throw error;
      }
      await watch(job.job,(label,progress)=>{if(isCurrent())report(label,progress);});
      if(!isCurrent())return;
      const updated=await api(prefix);
      if(!isCurrent()||updated.source?.file!==source)return;
      const item=updated.clips?.items?.find(clip=>clip.id===updated.clips.complete_id);
      if(!item)throw Error("未找到刚生成的剪辑，请检查项目中的成片。");
      const exported=updated.exports.find(record=>record.id===item.export);
      p=updated;
      clipId=item.id;
      if(exported)selected=exported.id;
      paint();
      const status=exported?(item.complete?.complete===true?"已导出 "+exported.duration.toFixed(1)+" 秒成片。":
        "已导出 "+exported.duration.toFixed(1)+" 秒待复核成片。请查看提纲和结尾。"):"已保存待复核方案。请查看提纲。";
      const completed=exported?[exported]:[];
      paintClipTask(status+subtitleExportNotice(completed)+skippedExplanationNotice(completed),"done");
      focusCompleteClip(item);
    },button,"正在生成…");
  }finally{button.disabled=false;}
}
$("clipFieldOptions").onsubmit=event=>{
  event.preventDefault();
  run(generateFieldCut);
};
async function generateFieldCut(){
  if(!p?.source)throw Error("请先导入实拍视频。");
  const project=p.id,source=p.source.file,prefix=path("");
  const isCurrent=()=>p?.id===project&&p.source?.file===source;
  const button=$("clipFieldGenerate");
  const inputs={source,preset:$("clipFieldPreset").value,maximum:$("clipFieldMaximum").valueAsNumber,focus:$("clipFieldFocus").value.trim()};
  button.disabled=true;
  try{
    await trackClipTask("generate","正在分析实拍素材…",async report=>{
      let job;
      try{job=await api(prefix+"/clips/field-cut",inputs);}
      catch(error){
        if(error.status===404&&error.message==="Not Found")throw Error("此版本暂不支持实拍成片。");
        throw error;
      }
      const result=await watch(job.job,progress=>{if(isCurrent())report(progress);});
      if(!isCurrent())return;
      const updated=await api(prefix);
      if(!isCurrent()||updated.source?.file!==source)return;
      const item=updated.clips?.items?.find(candidate=>candidate.id===result?.id);
      if(!item)throw Error("未找到已保存的成片方案，请重新生成。");
      p=updated;
      clipId=item.id;
      paint();
      paintClipTask("实拍成片方案已生成。可以预览并调整。","done");
      if(tab==="clips")$("clipPlayAll").focus();
    },button);
  }finally{button.disabled=false;}
}
async function findClips() {
  const known=new Set((p.clips?.items||[]).map(item=>item.id));
  const cfg=clipCandidateSettings();
  const project=p.id,source=p.source?.file;
  const prefix=path("");
  const method=cfg.model?clipModelProvider(cfg.model.provider).label:cfg.ai?"规则与本地复核":"规则";
  return trackClipTask("generate","正在使用 "+method+" 生成候选…",async report=>{
    if(cfg.model?.allow_remote)$("clipModelConsent").checked=false;
    const j=await api(prefix+"/clip-candidates",cfg);await watch(j.job,report);
    const updated=await api(prefix);
    if(p?.id!==project||p.source?.file!==source||updated.source?.file!==source){
      throw Error("项目或原片已变更，请重新生成候选。");
    }
    p=updated;
    const created=(p.clips?.items||[]).filter(item=>!known.has(item.id));
    if(created.length)clipId=created[0].id;
    paint();
    paintClipTask(created.length?"已生成 "+created.length+" 条候选。当前可预览第一条。":p.clips?.method||"本次没有生成候选。","done");
    return created;
  });
}
bind("clipFind",async()=>{
  if((await findClips()).length)$("clipPlayAll").focus();
});
bind("clipAuto",async()=>{
  const candidates=await findClips();
  const ids=candidates.filter(item=>!item.review_required).slice(0,3).map(item=>item.id);
  if(!ids.length){
    if(candidates.length)paintClipTask("已生成待复核候选。试听首尾后可逐条导出。","done");
    return;
  }
  clipId=ids[0];
  await batch(ids);
});
bind("clipNew",async()=>{
  const duration=p.source.duration,start=Math.min($("clipOriginal").currentTime,Math.max(0,duration-1));
  openClip({...clipDefault,segments:[{start,end:Math.min(duration,start+25)}]});paintClipList();
});
async function preview(segments){
  if(!segments.length||segments.some(at=>!at||!(at.start<at.end&&at.start>=0&&at.end<=p.source.duration+.03))){
    throw Error("请选择片段并检查起止时间。");
  }
  const v=$("clipOriginal"), [first,...rest]=segments;
  $("clipOutput").pause();
  remainingPreview=rest;
  v.currentTime=first.start;
  clipEnd=first.end;
  await v.play();
}
bind("clipPlay",()=>preview([takeSegments()[clipSegment]]));
bind("clipPlayAll",()=>preview(takeSegments()));
bind("clipAdd",async()=>{
  const current=takeSegments();if(current.length>=12)throw Error("每条最多 12 段。");
  checkpoint();
  const start=Math.min($("clipOriginal").currentTime,Math.max(0,p.source.duration-1));
  clipSegment=current.length;
  current.push({start,end:Math.min(p.source.duration,start+12)});
  paintSegments(current);
});
bind("clipUndo",async()=>{
  const point=clipUndoStack.pop();
  if(!point)return;
  clipSegment=point.selected;clipFacts=point.facts;
  paintSegments(point.segments);paintFacts();
  $("clipUndo").disabled=!clipUndoStack.length;
});
bind("clipAddFact",async()=>{
  if(clipFacts.length>=6)throw Error("每条最多 6 张重点卡。");
  const seg=takeSegments()[clipSegment];
  if(!seg||seg.start>=seg.end)throw Error("请先选择有效的片段。");
  checkpoint();clipFacts.push({start:seg.start,end:Math.min(seg.end,seg.start+5),label:"",value:""});
  paintFacts();$("clipFacts").lastElementChild.querySelector("input").focus();
});
function paintSeams(){
  const box=$("clipSeamList");box.replaceChildren();box.hidden=false;
  if(!seamResults.length){box.append(node("p","没有跨段接缝。"));return;}
  for(const seam of seamResults){
    const row=node("div",undefined,"clip-seam");
    row.append(node("b","第 "+(seam.index+1)+" → "+(seam.index+2)+" 段 · "+clipStamp(seam.time)));
    row.append(node(seam.risk?"small":"span",seam.risk?"切点靠近发声，请试听":"未检测到明显断字"));
    const actions=node("div",undefined,"clip-seam-actions");
    const listen=node("button","试听前后各 2 秒");
    listen.onclick=()=>run(()=>{const plan=takeSegments();const a=plan[seam.index],b=plan[seam.index+1];
      return preview([{start:Math.max(a.start,a.end-2),end:a.end},{start:b.start,end:Math.min(b.end,b.start+2)}]);});
    actions.append(listen);
    for(const [n,key,edge] of [[seam.index,"end",seam.out],[seam.index+1,"start",seam.entry]]){
      if(edge.suggested===undefined||takeSegments()[n].locked)continue;
      const adjust=node("button",(key==="end"?"前段终点 ":"后段起点 ")+edge.suggested.toFixed(3)+" 秒");
      adjust.onclick=()=>run(async()=>{
        const plan=takeSegments(), segment=plan[n];
        const next={...segment,[key]:edge.suggested};
        if(next.end-next.start<.2)throw Error("微调会让片段过短。");
        checkpoint();plan[n]=next;paintSegments(plan);msg("切点已调整。");
      });actions.append(adjust);
    }
    row.append(actions);box.append(row);
  }
}
bind("clipCheckSeams",async()=>{
  const draft=clipDraft(), plan=JSON.stringify(draft.segments);
  const job=await api(path("/clips/review"),draft), result=await watch(job.job);
  if(plan!==JSON.stringify(takeSegments()))return;
  seamPlan=plan;seamResults=result;paintSeams();msg("接缝检查完成。");
});
bind("clipTranscriptSync",async()=>paintTranscript($("clipOriginal").currentTime));
bind("clipSave",async()=>{const s=await authorClip();clipId=s.id;await refresh();msg("剪辑已保存。");});
bind("clipRender",async()=>{const s=await authorClip();clipId=s.id;await batch([s.id]);});
bind("clipBatch",async()=>{
  const ids=(p.clips?.items||[]).filter(s=>clipChecks.has(s.id)).map(s=>s.id);
  if(!ids.length)throw Error("先勾选要导出的候选。");
  if(ids.includes(clipId))await authorClip();
  await batch(ids);
});
