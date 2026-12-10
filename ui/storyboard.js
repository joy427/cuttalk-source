"use strict";

let activeStoryboard = "";
let pictureDraft = "";
let visualPreviewEnd = null;

function previewFrame(frame, description) {
  if (!p.source || busy) return;
  const start = Math.max(0, frame.t - 1);
  const end = Math.min(p.source.duration, frame.t + 4);
  $("start").value = start.toFixed(2);
  $("end").value = end.toFixed(2);
  $("refPlayer").pause();
  previewEnd = null;
  const player = $("visualPlayer");
  setPlayer(player, path("/asset/" + p.source.file));
  visualPreviewEnd = end;
  player.currentTime = start;
  player.play().catch(() => msg("已定位。请点击播放。"));
  document.querySelectorAll(".frame-tile").forEach(tile => {
    tile.setAttribute("aria-pressed", String(tile.dataset.frame === frame.id));
  });
  const event = p.visual.events.find(e => e.frame === frame.id);
  const comparison = $("frameCompare");
  comparison.replaceChildren();
  if (event) {
    const before = p.visual.frames.find(f => f.id === event.before);
    for (const [f,title] of [[before,"上一采样帧"],[frame,"当前采样帧"]]) {
      const fig = node("figure");
      const image = node("img");
      image.alt = title;
      image.src = path("/visual/" + p.visual.folder + "/" + f.id);
      fig.append(image,node("figcaption",title + " · " + f.t.toFixed(1) + " 秒"));
      comparison.append(fig);
    }
  }
  const detail = description || ("时间轴关键帧 " + frame.t.toFixed(1) + " 秒");
  pictureDraft = "参考「" + p.title + "」" + start.toFixed(1) + "–" + end.toFixed(1) + " 秒。" + detail +
    "。请用我的道具拍一个相似结构的原创镜头，为前后两个状态各设计一个可见的动作。";
  $("visualSelection").textContent = "已选 " + start.toFixed(1) + "–" + end.toFixed(1) + " 秒 · " + detail;
  $("visualUse").hidden = false;
  $("visualUse").textContent = p.shots.some(s => s.take) ? "用选段创建翻拍项目 →" : "用选中画面写拍摄卡 →";
}

function frameButton(frame, caption, detail, source) {
  const button = node("button", undefined, "frame-tile");
  button.type = "button";
  button.dataset.frame = frame.id;
  const img = document.createElement("img");
  img.alt = "";
  img.loading = "lazy";
  img.src = path("/visual/" + source.folder + "/" + frame.id);
  button.append(img, node("span", frame.t.toFixed(1) + " 秒"), node("small", caption));
  button.onclick = () => previewFrame(frame, detail);
  return button;
}

function paintStoryboard() {
  const info = p.visual;
  const key = p.id + "/" + (info?.folder || "");
  $("storyboard").hidden = !p.source;
  if (key === activeStoryboard) return;
  activeStoryboard = key;
  visualPreviewEnd = null;
  $("frameCompare").replaceChildren();
  setPlayer($("visualPlayer"), "");
  pictureDraft = "";
  $("visualSelection").textContent = "";
  $("visualUse").hidden = true;
  $("storyQuery").value = "";
  $("matchInfo").textContent = "";
  $("searchMatches").replaceChildren();
  $("visualSearch").hidden = !info?.semantic;
  $("timedFrames").replaceChildren();
  $("changeFrames").replaceChildren();
  $("coverage").textContent = p.visual_error || (info ?
    (info.spans === 1 ? "连续抽样" : "分 " + info.spans + " 个时间段抽样") +
    "，覆盖约 " + info.coverage_s + " 秒，保留 " + info.frames.length + " 帧。画面分析用时 " +
    info.elapsed_s.toFixed(1) + " 秒。" + (info.problem || "") : "暂无画面索引，已有实拍可继续使用。");
  $("indexFrames").textContent = info ? "重新分析画面" : "分析原片";
  $("frameGroups").hidden = !info;
  if (!info) return;
  const byID = new Map(info.frames.map(f => [f.id, f]));
  for (const event of info.events) {
    const f = byID.get(event.frame);
    const detail = "与前一采样帧相比，约 " + event.changed + "% 的缩略图像素发生明显变化";
    $("changeFrames").append(frameButton(f, "画面变化 · " + event.changed + "%", detail, info));
  }
  if (!info.events.length) $("changeFrames").append(node("p", "无明显画面变化。可按时间浏览。"));
  for (const f of info.frames) $("timedFrames").append(frameButton(f, "定位原片", "", info));
}

$("visualPlayer").ontimeupdate = () => {
  const player = $("visualPlayer");
  if (visualPreviewEnd !== null && player.currentTime >= visualPreviewEnd) {
    player.pause();
    visualPreviewEnd = null;
  }
};

bind("indexFrames", async () => {
  const job = await api(path("/visual"), {});
  await watch(job.job);
  await refresh();
  msg("画面分析已更新。");
});
bind("visualUse", async () => {
  if (!pictureDraft) return;
  if (p.shots.some(s => s.take)) {
    const draft = await api("/api/projects", {title:p.title.slice(0,64) + " · 画面翻拍",idea:pictureDraft,resources:p.resources});
    await list(draft.id);
  } else {
    $("idea").value = pictureDraft;
  }
  show("shots");
  $("idea").focus();
});
$("visualSearch").onsubmit = e => {
  e.preventDefault();
  run(async () => {
    const query = $("storyQuery").value.trim();
    if (!query) return;
    $("matchInfo").textContent = "正在本机检索…";
    $("searchMatches").replaceChildren();
    try {
      const {matches} = await api(path("/visual/search"), {query});
      $("matchInfo").textContent = "按与「" + query + "」的相似度排序。";
      for (const f of matches) $("searchMatches").append(frameButton(f, "预览片段", "检索词「" + query + "」，画面内容请以预览为准", p.visual));
    } catch (error) {
      $("matchInfo").textContent = "";
      throw error;
    }
  });
};
