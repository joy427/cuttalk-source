"use strict";

const dirFields = {question:"dirQuestion", a:"dirA", b:"dirB", resources:"dirResources",
  focus:"dirFocus", observation:"dirObservation", method:"dirMethod", style:"dirStyle", seconds:"dirSeconds", method_at:"dirMethodAt"};
let dirProject = null, dirVersion = null, dirRef = null, dirClock = 0, dirFrame = 0, dirBeat = -1;

function directionInput() {
  const data=Object.fromEntries(Object.entries(dirFields).map(([key,id])=>[key,$(id).value.trim().replace(/\s+/g," ")]));
  data.seconds=Number(data.seconds);
  data.method_at=Number(data.method_at);
  return data;
}
function updateDirectionChanges() {
  const d=p?.direction, values=directionInput();
  const original=d?.reference?.file===p?.source?.file ? d?.reference : null;
  const dirty=d && (Object.keys(values).some(k=>values[k]!==d.brief[k]) ||
    ["file","start","end"].some(k=>dirRef?.[k]!==original?.[k]));
  $("dirChanged").hidden=!dirty;
  $("dirAdopt").disabled=Boolean(dirty);
  if(d && !dirty)$("dirExport").href=path("/direction/script.fountain");
  else $("dirExport").removeAttribute("href");
}
for(const id of Object.values(dirFields))$(id).addEventListener("input",updateDirectionChanges);

function fillDirection(brief) {
  for (const [key,id] of Object.entries(dirFields)) $(id).value = brief[key] ?? "";
  $("dirMethodAt").value = brief.method_at ?? 2;
  $("dirMethodRow").hidden = !$("dirMethod").value.trim();
  updateDirectionChanges();
}
$("dirMethod").oninput = () => { $("dirMethodRow").hidden = !$("dirMethod").value.trim(); };
function setDirectionRef(ref) {
  dirRef = ref;
  $("dirRefRow").hidden = !ref;
  $("dirRefText").textContent = ref ? ref.name+" · "+ref.start+"–"+ref.end+" 秒" : "";
  updateDirectionChanges();
}
function stopDirection() {
  cancelAnimationFrame(dirFrame);
  dirFrame = 0;
  $("dirPlay").textContent = "播放预演";
}

function paintDirection() {
  const d = p.direction;
  $("dirUseRange").hidden = !p.source;
  if (dirProject === p.id && dirVersion === (d?.key ?? null)) return;
  dirProject = p.id;
  dirVersion = d?.key ?? null;
  stopDirection();
  fillDirection(d?.brief ?? {style:"blind", seconds:24, resources:p.resources});
  setDirectionRef(d?.reference && d.reference.file===p.source?.file ? d.reference : null);
  $("dirResult").hidden = !d;
  $("direction").classList.toggle("has-design",Boolean(d));
  if (!d) return;
  $("dirTitle").textContent = d.brief.question;
  $("dirCredit").textContent = d.style_name+" · "+d.writer;
  $("dirAdopt").textContent = d.adopted ? "打开实拍项目" : "建立实拍项目";
  $("dirExport").href = path("/direction/script.fountain");
  $("dirScrub").max = d.brief.seconds;
  const chapters = $("dirChapters");
  chapters.replaceChildren();
  let start = 0;
  for (const [i,s] of d.shots.entries()) {
    const at = start, button = node("button", (i+1)+" · "+s.role);
    button.onclick = () => { stopDirection(); seekDirection(at); };
    chapters.append(button);
    start += s.seconds;
  }
  dirBeat = -1;
  seekDirection(0);
}

function drawBoard(d, shot, progress) {
  const canvas = $("dirCanvas"), c = canvas.getContext("2d");
  const ink = "#f5efdd", green = "#c4df8c", thin = "#8b9c92";
  const wood = /木纹|木板/.test(d.brief.resources);
  function rect(x,y,w,h,colour) { c.fillStyle=colour; c.fillRect(x,y,w,h); }
  function pathLine(points, colour, width=2) {
    c.beginPath(); c.moveTo(...points[0]);
    for (const point of points.slice(1)) c.lineTo(...point);
    c.strokeStyle=colour; c.lineWidth=width; c.stroke();
  }
  function label(value,x,y,max=305,size=20,colour=ink) {
    c.font="600 "+size+"px 'Microsoft YaHei',sans-serif"; c.fillStyle=colour;
    let s=String(value);
    if (c.measureText(s).width>max) {
      while(s.length && c.measureText(s+"…").width>max) s=s.slice(0,-1);
      s+="…";
    }
    c.fillText(s,x,y);
  }
  // A reusable object proxy preserves screen position across cuts. The sample has visible wood grain.
  function subject(x,y,scale,lit) {
    c.save(); c.translate(x,y); c.scale(scale,scale);
    c.fillStyle="#101c17"; c.beginPath();c.ellipse(lit?12:0,24,48,8,0,0,Math.PI*2);c.fill();
    rect(-46,-29,92,49,lit?"#c3ab84":"#dfcda5"); rect(-46,20,92,5,"#977d5b");
    if (wood) {
      for(let i=0;i<5;i++){
        c.beginPath(); c.moveTo(-44,-23+i*9);c.bezierCurveTo(-15,-29+i*9,4,-10+i*8,44,-23+i*9);
        c.strokeStyle=lit?"#715e47":"#ac9876";c.lineWidth=1.8;c.stroke();
      }
    } else {
      pathLine([[-34,-14],[6,-14],[16,-4],[34,-4]],"#947d60",2.4);
      pathLine([[-34,4],[-10,4]],"#947d60",2);
    }
    c.restore();
  }
  function focus(x,y,r) {
    for (const [dx,dy] of [[-1,-1],[1,-1],[-1,1],[1,1]])
      pathLine([[x+dx*(r-10),y+dy*r],[x+dx*r,y+dy*r],[x+dx*r,y+dy*(r-10)]],green,3);
  }
  const L=shot.layout, split=["split","detail","compare"].includes(L);
  rect(0,0,360,640,"#21332d");
  for(const y of [135,252,369,486])pathLine([[18,y],[342,y]],"#34473f",1);
  if(split){
    for(const [i,y] of [190,398].entries()){
      rect(22,y-86,316,165,i?"#46544a":"#505e51");
      subject(180,y,L==="detail"?2.6:1.7,i);
      if(L==="detail")focus(183,y,46);
      rect(30,y-78,32,30,"#20382d");label(i?"B":"A",39,y-55,26,21,green);
      if(L==="compare")label(i?d.brief.b:d.brief.a,40,y+68,277,17);
    }
  } else if(L==="reveal") {
    for(const [i,x] of [97,258].entries()){
      pathLine([[x,210],[x,295],[x+(i?-32:32),322]],thin,4);
      subject(x,361,1.34,i); focus(x,361,69);
      label(i?"B":"A",x-10,192,40,29,green);
      label(i?d.brief.b:d.brief.a,x-64,462,130,16);
    }
  } else {
    const moving=L==="move", t=moving?progress:(L==="hold"?1:0);
    pathLine([[35,368],[325,368]],thin,2);
    subject(183,330,L==="pov"?1.65:2.4,t>.48);
    if(L!=="pov")focus(186,315,44);
    if(moving){
      pathLine([[69,202],[286,202],[275,193]],green,3);
      rect(64+206*t,191,9,22,green);
      label(d.brief.a,38,162,135,16);label(d.brief.b,194,162,130,16);
    } else if(L==="mark") {
      pathLine([[64,419],[123,362],[131,366]],green,4);
    } else if(L==="hold"){
      label("回看同一处",112,445,200,21,green);
    }
  }
  rect(0,0,360,68,"#192b24");label("构图预演  /  9:16",23,43,290,19,green);
  if(d.brief.focus && ["detail","mark","hold","compare"].includes(L))label(d.brief.focus,25,510,310,17,green);
  label(shot.role,22,557,310,32);label(shot.camera,23,598,317,19,"#becdc1");
}

function seekDirection(t) {
  const d=p?.direction;
  if(!d)return;
  dirClock=Math.max(0,Math.min(t,d.brief.seconds));
  let start=0, i=0;
  while(i<d.shots.length-1 && dirClock>=start+d.shots[i].seconds)start+=d.shots[i++].seconds;
  const s=d.shots[i];
  if(i!==dirBeat){
    dirBeat=i;
    $("dirCanvas").setAttribute("aria-label",s.role+"，"+s.camera+"。"+s.action);
    const root=$("dirDetail");
    root.replaceChildren(node("h3",s.role+" · "+start+"–"+(start+s.seconds)+" 秒"));
    for(const [name,text] of [["镜头衔接",s.logic],["机位与构图",s.camera],["画面动作",s.action],["台词",s.line],["拍摄备注",s.note]]){
      if(text)root.append(node("strong",name),node("p",text));
    }
    if([...s.line].length>s.seconds*5)root.append(node("small","台词较长。试读后可删减台词或延长镜头。"));
    [...$("dirChapters").children].forEach((button,n)=>button.setAttribute("aria-pressed",String(n===i)));
  }
  $("dirScrub").value=dirClock;
  $("dirTime").value=dirClock.toFixed(1)+" / "+d.brief.seconds+" 秒";
  drawBoard(d,s,(dirClock-start)/s.seconds);
}
$("dirPlay").onclick=()=>{
  if(dirFrame){stopDirection();return;}
  if(dirClock>=p.direction.brief.seconds)seekDirection(0);
  const epoch=performance.now()-dirClock*1000;
  $("dirPlay").textContent="暂停";
  function tick(now){
    if(tab!=="direction" || document.hidden){stopDirection();return;}
    seekDirection((now-epoch)/1000);
    if(dirClock>=p.direction.brief.seconds){stopDirection();return;}
    dirFrame=requestAnimationFrame(tick);
  }
  dirFrame=requestAnimationFrame(tick);
};
document.addEventListener("visibilitychange",()=>{if(document.hidden)stopDirection();});
$("dirScrub").oninput=()=>{stopDirection();seekDirection(Number($("dirScrub").value));};
bind("dirDetach",async()=>setDirectionRef(null));
bind("dirAdjust",async()=>{$("dirQuestion").focus();$("dirQuestion").scrollIntoView({block:"center"});});
bind("dirUseRange",async()=>{
  setDirectionRef({file:p.source.file,name:p.source.name,...range()});
  show("direction");$("dirMethod").focus();
  msg("参考选段已添加。");
});
bind("directionSample",async()=>{fillDirection(await api("/api/direction/sample"));msg("已填入示例。");});
for(const [id,writer] of [["dirGenerate","structured"],["dirWrite","local"]]){
  bind(id,async()=>{
    const data=directionInput();
    stopDirection();
    const job=await api(path("/direction"),{...data,reference:dirRef,writer,base:dirVersion});
    await watch(job.job);await refresh();
    $("dirResult").scrollIntoView({block:"start"});
    msg("分镜已保存。");
  });
}
bind("dirAdopt",async()=>{
  const result=await api(path("/direction/adopt"),{key:p.direction.key});
  await list(result.project);show("shots");
  msg("实拍项目已打开。");
});
