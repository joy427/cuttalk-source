"use strict";
const $=id=>document.getElementById(id);
const productName=$("productName").textContent;
const labels={home:"首页",clips:"短片剪辑",direction:"拍法设计",source:"参考与选段",shots:"实拍工作台",exports:"成片与字幕",exp:"流量实验"};
const requestedTab=location.hash.slice(1);
let p=null,selected="",busy=false,tab=Object.hasOwn(labels,requestedTab)?requestedTab:new URLSearchParams(location.search).has("project")?"clips":"home",previewEnd=null;
let exportRevealAvailable=false;
function node(tag,txt,cls){const el=document.createElement(tag);if(txt!==undefined)el.textContent=txt;if(cls)el.className=cls;return el}
function httpsLink(value){
 if(typeof value!=="string")return "";
 try{
  const url=new URL(value);
  return url.protocol==="https:"&&url.hostname&&!url.username&&!url.password?url.href:"";
 }catch{return ""}
}
function msg(text,error=false){
 const n=$("notice");n.hidden=!text;$("noticeText").textContent=text;n.className=error?"err":"";
}
async function api(url,body){
 const opt={headers:{"X-ShotBench":"local"}};
 if(body!==undefined){opt.method="POST";if(body instanceof FormData)opt.body=body;
 else{opt.headers["Content-Type"]="application/json";opt.body=JSON.stringify(body)}}
 const r=await fetch(url,opt);let value;try{value=await r.json()}catch{throw Error("连接中断。请重启"+productName+"。")}
 if(!r.ok){
  const error=Error(typeof value?.detail==="string"?value.detail:"请检查输入或文件格式。");
  error.status=r.status;
  throw error;
 }
 return value;
}
function path(route){if(!p)throw Error("请先打开一个项目。");return "/api/p/"+p.id+route}
async function run(fn){if(busy)return;busy=true;document.body.setAttribute("aria-busy","true");try{await fn()}catch(e){msg(e.message,true)}finally{busy=false;document.body.removeAttribute("aria-busy")}}
function bind(id,fn){$(id).addEventListener("click",()=>run(fn))}
function show(where){
 const previous=tab;
 tab=Object.hasOwn(labels,where)?where:"home";
 history.replaceState(null,"","#"+tab);
 if(tab!=="source"){$("visualPlayer").pause();$("refPlayer").pause();}
 if(tab!=="exports")$("outPlayer").pause();
 if(tab!=="clips"){$("clipOriginal").pause();$("clipOutput").pause();}
 const independent=tab==="home";
 for(const id of Object.keys(labels))$(id).hidden=id!==tab||(!p&&!independent);
 $("empty").hidden=!!p||independent;
 $("homeContinue").hidden=!p;
 $("homeNew").classList.toggle("primary",!p);
 $("homeProject").hidden=!p;
 $("homeProject").textContent=p?"当前项目 · "+p.title:"";
 $("crumb").textContent=independent||!p?"工作台":p.title;
 $("heading").textContent=labels[tab];
 document.title=productName+" · "+labels[tab];
 for(const button of document.querySelectorAll("[data-tab]")){
  if(button.dataset.tab===tab){
   button.setAttribute("aria-current","page");
   const group=button.closest("details");
   if(group)group.open=true;
  }else button.removeAttribute("aria-current");
 }
 if(previous!==tab){msg("");window.scrollTo(0,0);}
}
for(const el of document.querySelectorAll("[data-tab],[data-goto]"))el.onclick=()=>{if(!busy)show(el.dataset.tab||el.dataset.goto)};
function option(select,label,value){select.add(new Option(label,value))}
async function list(id){const items=await api("/api/projects");$("projects").replaceChildren();for(const x of items)option($("projects"),x.title,x.id);
 const linked=new URLSearchParams(location.search).get("project");const wanted=id||linked||localStorage.getItem("shotbench-project");const chosen=items.find(x=>x.id===wanted)||items[0];if(chosen)await loadProject(chosen.id);else{p=null;show(tab)}}
async function loadProject(id){$("trackSubFile").value="";p=await api("/api/p/"+id);const url=new URL(location.href);const version=url.searchParams.get("version");if(version&&p.exports.some(v=>v.id===version))selected=version;if(url.searchParams.has("project")){url.searchParams.set("project",id);history.replaceState(null,"",url)}localStorage.setItem("shotbench-project",id);$("projects").value=id;paint();if(p.job){await watch(p.job);await refresh()}}
async function refresh(){p=await api(path(""));paint()}
async function watch(jid,report=label=>msg(label)){
 for(;;){
  const job=await api("/api/jobs/"+jid);
  if(job.state==="error")throw Error(job.label);
  if(job.state==="done")return job.result;
  report(job.label+"…",job.progress);
  await new Promise(resolve=>setTimeout(resolve,800));
 }
}
function setPlayer(el,url){if(!url){el.pause();el.removeAttribute("src");el.hidden=true;return}if(el.getAttribute("src")!==url)el.src=url;el.hidden=false}
function reading(c){
 const box=$("reading");box.replaceChildren();if(!c||!c.opening)return;
 box.append(node("strong","字幕开场线索 · "+c.opening.label),node("p","片中原句：“"+c.evidence+"”"));
 if(c.opening.plan)box.append(node("p",c.opening.plan));else box.append(node("p","未找到开场线索。"))
}
function brief(c){if(!c)return "";return c.opening?.plan?c.opening.plan+"\n选题线索："+c.title:c.text}
function paint(){
 const a=p.source;
 setPlayer($("refPlayer"),a?path("/asset/"+a.file):"");$("sourceInfo").textContent=a?a.name+" · "+a.duration+" 秒 · "+p.rows.length+" 段字幕":"优先使用导入的字幕。有声素材可在本机转写。";
 $("start").value=0;$("end").value=a?Math.min(30,a.duration):"";previewEnd=null;
 $("candidates").replaceChildren();reading(p.ideas[0]);for(const [i,c] of p.ideas.entries()){const b=node("button",c.start.toFixed(1)+"–"+c.end.toFixed(1)+" 秒 · "+c.title,"choice");b.onclick=()=>{if(busy)return;document.querySelectorAll("#candidates button").forEach(x=>x.classList.remove("current"));b.classList.add("current");$("start").value=c.start.toFixed(2);$("end").value=c.end.toFixed(2);reading(c);$("idea").value=brief(c);$("refPlayer").currentTime=c.start};$("candidates").append(b)}
 if(!p.ideas.length)$("candidates").append(node("p",a?"未找到口播片段，可手动选段。":"导入视频后选段。"));
 $("idea").value=p.idea||brief(p.ideas[0]);$("resources").value=p.resources||"";cards();paintDirection();paintClips();
 const e=p.experiment||{};$("primaryMetric").value=e.primary||"average_seconds";$("compareMetric").value=$("primaryMetric").value;$("hyp").value=e.hypothesis||"";$("origin").value=e.reference_url||"";$("armA").value=e.arms?.A||"";$("armB").value=e.arms?.B||"";
 if(!p.exports.some(x=>x.id===selected))selected=p.exports[0]?.id||"";versions();samples();paintStoryboard();show(tab)
}
function field(parent,label,tag,cls,value,type){const l=node("label",label);const el=node(tag);if(type)el.type=type;el.className=cls;if(value!==undefined)el.value=value;l.append(el);parent.append(l);return el}
function cards(){const root=$("cards");root.replaceChildren();p.shots.forEach((s,i)=>{
 const art=node("article");art.dataset.shot=s.id;const head=node("div",undefined,"cardhead");head.append(node("h2","镜头 "+(i+1)),node("span",s.take?s.take.name+" · "+s.take.duration+" 秒":"待补实拍"));art.append(head);
 if(s.role)art.append(node("p",s.role+" · "+s.camera),node("small",s.logic));
 if(s.note)art.append(node("small","拍摄备注 · "+s.note));
 field(art,"画面动作","textarea","action",s.action);field(art,"口播 / 字幕","textarea","line",s.line);
 const row=node("div",undefined,"pair");for(const [label,key] of [["素材起点（秒）","offset"],["取用时长（秒）","seconds"]]){const el=field(row,label,"input",key,s[key],"number");el.step=".01";el.min=key==="offset"?"0":".2"}art.append(row);
 const upload=field(art,"绑定实拍素材","input","takeFile",undefined,"file");upload.accept="video/*,.mkv";upload.onchange=()=>run(async()=>{if(!upload.files[0])return;await saveCards();const f=new FormData();f.append("video",upload.files[0]);msg("正在读取实拍素材…");await api(path("/take/"+s.id),f);await refresh();msg("实拍已绑定。")});
 if(s.take){const link=node("a","查看已绑定素材 ↗");link.href=path("/asset/"+s.take.file);link.target="_blank";art.append(link)}
 root.append(art)});$("assemble").hidden=!p.shots.length}
async function saveCards(){const shots=[...$("cards").children].map(el=>{const val=k=>el.querySelector("."+k).value;return{id:el.dataset.shot,action:val("action"),line:val("line"),offset:Number(val("offset")),seconds:Number(val("seconds"))}});await api(path("/shots"),{shots})}
const exportNames={track:"人物跟拍",remake:"A · 主剪版",control:"B · 对照版"};
function skippedExplanationNotice(exports){
 const count=exports.reduce((total,item)=>{
  const skipped=item?.explainer?.skipped_no_space;
  return total+(Array.isArray(skipped)?skipped.length:0);
 },0);
 return count ? "留白不足，已跳过 "+count+" 处图解。" : "";
}
function versions(){
 const root=$("versions");
 root.replaceChildren();
 const e=p.exports.find(x=>x.id===selected);
 for(const v of p.exports){
  const button=node("button",undefined,"choice"+(e===v?" current":""));
  button.dataset.exportId=v.id;
  button.setAttribute("aria-pressed",String(e===v));
  button.append(
   node("span",v.title||exportNames[v.mode]||"原片选段","clip-card-title"),
   node("small",(v.framing==="wide"?"16:9":"9:16")+" · "+v.duration+" 秒"),
   node("small",new Date(v.created).toLocaleString())
  );
  button.onclick=()=>{
   selected=v.id;
   const url=new URL(location.href);
   url.searchParams.set("project",p.id);
   url.searchParams.set("version",selected);
   history.replaceState(null,"",url);
   versions();
   root.querySelector(".current").focus({preventScroll:true});
  };
  root.append(button);
 }
 if(!e)root.append(node("p","暂无成片","clip-list-empty"));
 $("exportEmptyPreview").hidden=!!e;
 $("exportFormat").textContent=e?(e.framing==="wide"?"16:9":"9:16")+" · "+e.duration+" 秒":"";
 const timing=e?.elapsed_s!=null?"导出用时 "+e.elapsed_s.toFixed(2)+" 秒"+(e.cues!=null?" · "+e.cues+" 条字幕": " · 复用 "+e.reused+" / "+e.parts+" 个镜头"):"";
 $("renderTiming").textContent=[timing,skippedExplanationNotice([e])].filter(Boolean).join(" · ");
 const base=e?path("/export/"+e.id+"/"):"";setPlayer($("outPlayer"),e?base+"short.mp4":"");
 const downloads=$("downloads");downloads.replaceChildren();
 if(e){
  downloads.append(exportDownloadLink(base,"short.mp4","下载 MP4"));
  if(exportRevealAvailable){const reveal=node("button","打开文件夹");bindExportReveal(reveal,e);downloads.append(reveal);}
  for(const [name,label] of [["captions.srt","下载字幕 SRT"],...exportSubtitleTracks(e)])downloads.append(exportDownloadLink(base,name,label));
 }
}
function exportSubtitleTracks(exported){
 return [["zh","captions.zh.srt","下载中文 SRT"],["en","captions.en.srt","下载英文 SRT"]]
  .filter(([language,name])=>exported?.subtitle_files?.[language]===name)
  .map(([,name,label])=>[name,label]);
}
function exportDownloadLink(base,name,label){
 const link=node("a",label,name==="short.mp4"?"button primary":"button");
 link.href=base+name+"?download=true";link.download=name;
 return link;
}
function bindExportReveal(button,exported,feedback=msg){
 const project=p?.id,exportId=exported?.id;
 const available=exportRevealAvailable&&!!project&&!!exportId;
 button.hidden=!available;
 button.type="button";
 button.onclick=available?()=>run(async()=>{
  if(p?.id!==project)return;
  button.disabled=true;
  try{
   const result=await api("/api/p/"+encodeURIComponent(project)+"/export/"+encodeURIComponent(exportId)+"/reveal",{});
   if(result?.opened!==true)throw Error("未能打开导出文件夹。");
   feedback("已打开导出文件夹。");
  }catch(error){
   if(feedback===msg)throw error;
   feedback(error.message,true);
  }finally{button.disabled=false;}
 }):null;
}
const metricNames={views:"播放量",engaged:"有效观看",average_seconds:"平均观看秒数"};
$("compareMetric").onchange=()=>{if(p)samples()};
function samples(){
 const rows=p.experiment?.samples||[],key=$("compareMetric").value,name=metricNames[key];
 $("aCol").textContent="A "+name;$("bCol").textContent="B "+name;
 $("changeCol").textContent=key==="average_seconds"?"A 减 B（秒）":"A 相对 B";
 $("table").replaceChildren();$("sampleNotes").replaceChildren();
 for(const w of [24,72,168]){
   const lookup=k=>rows.find(s=>s.arm===k&&s.window===w)?.[key];const a=lookup("A"),b=lookup("B");let delta="—";
   if(a!=null&&b!=null){if(key==="average_seconds")delta=(a-b).toFixed(1);else if(b>0)delta=(100*(a/b-1)).toFixed(1)+"%"}
   const tr=node("tr");for(const v of [w+" 小时",a?.toLocaleString()??"—",b?.toLocaleString()??"—",delta])tr.append(node("td",v));$("table").append(tr)}
 for(const s of rows){const words=[s.arm+" · "+s.window+" 小时",s.source,"采样片龄 "+s.age+"h"];if(s.supplement)words.push("补充指标来自手工录入");if(s.engaged!=null)words.push("有效观看 "+s.engaged);if(s.average_seconds!=null)words.push("平均观看 "+s.average_seconds+" 秒");$("sampleNotes").append(node("p",words.join(" / "),"note"))}}
async function loadCapabilities(){
 const s=await api("/api/status");
 const version=$("appVersion");
 version.hidden=!s.version;
 version.textContent=s.version?"v"+String(s.version).replace(/^v/,""):"";
 syncClipModelStatus(s);
 if(exportRevealAvailable!==(s.export_reveal===true)){
  exportRevealAvailable=s.export_reveal===true;
  if(p){paintClipReveal();paintLosslessHistory();versions();}
 }
 loadClipModels().catch(()=>{});
 return s;
}
const projectDialog=$("newProjectDialog");
function openProjectDialog(){
 if(busy||projectDialog.open)return;
 $("newProjectName").value="";
 projectDialog.showModal();
}
$("new").onclick=openProjectDialog;
$("emptyNew").onclick=openProjectDialog;
$("homeNew").onclick=openProjectDialog;
$("emptyDemo").onclick=()=>$("demo").click();
$("homeDemo").onclick=()=>$("demo").click();
$("newProjectCancel").onclick=()=>projectDialog.close();
$("newProjectForm").onsubmit=event=>{
 event.preventDefault();
 const title=$("newProjectName").value.trim();
 if(!title)return;
 run(async()=>{
  const x=await api("/api/projects",{title});
  projectDialog.close();
  show("clips");
  await list(x.id);
  msg("项目已创建。");
 });
};
bind("demo",async()=>{const x=await api("/api/demo",{});await list(x.id);show(p.clips?.items?.length?"clips":"shots");msg("示例已打开。")});
$("projects").onchange=()=>run(async()=>{await loadProject($("projects").value);if(tab==="home")show("clips");msg("")});
$("ingest").onsubmit=ev=>{ev.preventDefault();run(async()=>{if(p.shots.length&&!confirm("更换原片会清空拍摄卡和素材绑定。继续？"))return;const f=new FormData(ev.target);f.set("analyze_visual",String($("includeFrames").checked));if(!f.get("subtitle")?.size)f.delete("subtitle");msg("导入原片…");const j=await api(path("/source"),f);await watch(j.job);await refresh();$("trackSubFile").value="";msg("原片分析完成。")})};
$("refPlayer").ontimeupdate=()=>{if(previewEnd!==null&&$("refPlayer").currentTime>=previewEnd){$("refPlayer").pause();previewEnd=null}};
function range(){const start=Number($("start").value),end=Number($("end").value);if(!p.source||!(end>start&&start>=0&&end<=p.source.duration+.01))throw Error("请先导入视频并选择有效起止时间。");return{start,end}}
bind("full",async()=>{if(!p.source)throw Error("请先导入参考原片。");$("start").value=0;$("end").value=p.source.duration;if(p.source.duration>180)$("refFrame").value="wide";updateTrackSubtitles()});
bind("audition",async()=>{const r=range();previewEnd=r.end;$("refPlayer").currentTime=r.start;await $("refPlayer").play()});
async function render(body){msg("准备导出…");const j=await api(path("/render"),body);const out=await watch(j.job);selected=out.id;show("exports");await refresh();msg("MP4 和字幕已导出。")}
async function renderPortrait(body){
  if($("trackSubFile").files.length){
    const file=$("trackSubFile").files[0];
    if(file.size>120000)throw Error("选段字幕请小于 120 KB。");
    body.subtitle=await file.text();
  }
  msg("正在准备竖屏成片…");
  const job=await api(path("/portrait"),body);
  const result=await watch(job.job);
  selected=result.id;show("exports");await refresh();
  msg("人物跟拍已导出。");
}

function updateTrackSubtitles(){
  $("trackSubPanel").hidden=$("refFrame").value!=="track";
}
$("refFrame").addEventListener("change",updateTrackSubtitles);
updateTrackSubtitles();

bind("cut",()=> $("refFrame").value==="track"?renderPortrait({mode:"track",...range()}):render({mode:"reference",framing:$("refFrame").value,...range()}));
for(const id of ["ai","quick"])bind(id,async()=>{if(p.shots.length&&!confirm("重新生成会替换拍摄卡。要保留已绑定的素材，请编辑原卡。继续？"))return;const j=await api(path("/plan"),{idea:$("idea").value,resources:$("resources").value,mode:id,seconds:Number($("target").value)});await watch(j.job);await refresh();msg("拍摄卡已生成，请核对事实和口播。")});
bind("save",async()=>{await saveCards();msg("拍摄卡已保存。")});
bind("render",async()=>{await saveCards();await render({mode:"remake",framing:$("ownFrame").value})});
bind("control",async()=>{await saveCards();await render({mode:"control",framing:$("ownFrame").value})});
async function saveExperiment(){await api(path("/experiment"),{A:$("armA").value,B:$("armB").value,hypothesis:$("hyp").value,primary:$("primaryMetric").value,reference_url:$("origin").value})}
bind("saveExp",async()=>{await saveExperiment();await refresh();msg("实验设计已保存。")});
bind("manual",async()=>{
 if(!$("checked").checked)throw Error("请先确认已核对视频、时间段和数据。");
 await saveExperiment();
 await api(path("/sample"),{method:"manual",arm:$("arm").value,window:Number($("window").value),views:$("views").value,engaged:$("engaged").value,average:$("average").value,confirm:true});
 $("checked").checked=false;
 for(const key of ["views","engaged","average"])$(key).value="";
 await refresh();
 msg("记录已保存。");
});
document.addEventListener("DOMContentLoaded",()=>{show(tab);run(()=>list());loadCapabilities().catch(()=>{})});
