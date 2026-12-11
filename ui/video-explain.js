"use strict";

(() => {
  const kinds = {
    data: "数据对照",
    flow: "过程图",
    timeline: "时间线",
    relationship: "关系图",
    space: "空间示意",
    emotion: "情绪提示",
  };
  const tracks = {
    calm: "舒缓氛围",
    pulse: "科技节拍",
    documentary: "纪实铺底",
    piano: "柔和钢琴",
    acoustic: "木质拨弦",
    lofi: "低保真律动",
    cinematic: "电影氛围",
    minimal: "极简留白",
  };
  const dialog = $("videoExplainDialog");
  const openButton = $("videoExplainOpen");
  const closeButton = $("videoExplainClose");
  const suggestButton = $("videoExplainSuggest");
  const addButton = $("videoExplainAdd");
  const saveButton = $("videoExplainSave");
  const retryButton = $("videoExplainRetry");
  const music = $("videoExplainMusic");
  const musicButton = $("videoExplainMusicSample");
  const completeMusic = $("clipCompleteMusic");
  const completeMusicButton = $("clipCompleteMusicSample");
  const status = $("videoExplainStatus");
  const cardsBox = $("videoExplainCards");
  const suggestionsBox = $("videoExplainSuggestions");
  const preview = $("videoExplainPreview");
  const player = $("videoExplainPlayer");
  let session = null;
  let sampleButton = null;
  const sample = new Audio();

  for (const select of [music, completeMusic]) {
    for (const [id, name] of Object.entries(tracks)) option(select, name, id);
  }

  function stopSample() {
    sample.pause();
    if (sampleButton) {
      sampleButton.textContent = "试听配乐";
      sampleButton.setAttribute("aria-pressed", "false");
      sampleButton = null;
    }
  }

  function listen(select, button, onError) {
    if (!Object.hasOwn(tracks, select.value)) return;
    if (button === sampleButton) {
      stopSample();
      return;
    }
    stopSample();
    sampleButton = button;
    sample.src = "/api/explain/music/" + encodeURIComponent(select.value) + ".wav";
    button.textContent = "停止试听";
    button.setAttribute("aria-pressed", "true");
    sample.play().catch(() => {
      if (sampleButton === button && !sample.paused) return;
      if (sampleButton === button) {
        stopSample();
        onError();
      }
    });
  }

  sample.addEventListener("ended", stopSample);
  musicButton.addEventListener("click", () => listen(music, musicButton, () => feedback("配乐试听暂不可用。", "error")));
  completeMusicButton.addEventListener("click", () => listen(completeMusic, completeMusicButton,
    () => paintClipTask("配乐试听暂不可用。", "error")));
  completeMusic.addEventListener("change", () => {
    stopSample();
    completeMusicButton.disabled = !Object.hasOwn(tracks, completeMusic.value);
  });
  $("clipCompleteForm").addEventListener("submit", stopSample);

  function sameSource(current) {
    return p?.id === current.project && p.source?.file === current.file;
  }

  function active(current) {
    return dialog.open && session === current && sameSource(current);
  }

  function feedback(text, type = "") {
    status.textContent = text;
    status.dataset.state = type;
  }

  function syncControls(current) {
    const workable = current.loaded && !current.operation && active(current);
    suggestButton.disabled = !workable || !current.hasSubtitles;
    suggestButton.title = current.hasSubtitles ? "" : "原片有字幕后可生成图解建议。";
    addButton.disabled = !workable;
    music.disabled = !workable;
    musicButton.disabled = !workable || !Object.hasOwn(tracks, music.value);
    saveButton.disabled = !workable || !current.dirty;
    retryButton.disabled = !!current.operation;
    retryButton.hidden = current.loaded || !!current.operation;
    closeButton.disabled = current.operation === "save";
    cardsBox.inert = !workable;
    suggestionsBox.inert = !workable;
  }

  function markDirty(current) {
    current.dirty = true;
    syncControls(current);
    $("videoExplainCount").textContent = String(current.cards.filter(card => card.enabled).length);
    if (status.dataset.state !== "dirty") feedback("改动待保存。", "dirty");
  }

  function tidyCards(rows) {
    return (Array.isArray(rows) ? rows : []).filter(row =>
      row && Object.hasOwn(kinds, row.kind) && Number.isFinite(row.start) &&
      Number.isFinite(row.end) && Array.isArray(row.items)
    ).map(row => ({
      id: row.id || crypto.randomUUID(),
      kind: row.kind,
      title: String(row.title || ""),
      items: row.items.filter(item => typeof item === "string"),
      start: row.start,
      end: row.end,
      enabled: row.enabled !== false,
      source: row.source && Number.isFinite(row.source.start) && Number.isFinite(row.source.end)
        ? {start: row.source.start, end: row.source.end, text: String(row.source.text || "")}
        : null,
    }));
  }

  function verifySource(current, value) {
    if (value.source && value.source !== current.file) throw Error("原片已更换。请重新打开图解面板。");
  }

  function fromServer(current, value) {
    verifySource(current, value);
    current.cards = tidyCards(value.cards);
    music.value = Object.hasOwn(tracks, value.music) ? value.music : "none";
  }

  async function request(current, operation, progress, work) {
    if (!active(current) || current.operation) return;
    current.operation = operation;
    feedback(progress);
    syncControls(current);
    try {
      await work();
    } catch (error) {
      if (active(current)) {
        const message = error.status === 404 ? "当前软件版本无法读取此项目的图解功能。" : error.message;
        feedback(message, "error");
      }
    } finally {
      current.operation = null;
      if (active(current)) {
        syncControls(current);
        if (operation === "save" && status.dataset.state === "success") closeButton.focus();
      }
    }
  }

  function sourcePreview(current, seconds) {
    if (!active(current) || !Number.isFinite(seconds)) return;
    stopSample();
    // Leave the editor's source position and any unsaved cuts intact.
    $("clipOriginal").pause();
    $("clipOutput").pause();
    preview.open = true;
    if (!player.hasAttribute("src")) setPlayer(player, path("/asset/" + encodeURIComponent(current.file)));
    player.pause();
    const jump = () => {
      if (active(current)) player.currentTime = Math.max(0, Math.min(seconds, player.duration || seconds));
    };
    if (player.readyState >= 1) jump();
    else {
      const ticket = ++current.seekTicket;
      player.addEventListener("loadedmetadata", () => {
        if (current.seekTicket === ticket) jump();
      }, {once:true});
    }
    player.focus({preventScroll:true});
    preview.scrollIntoView({block:"nearest"});
  }

  function descriptionFor(card) {
    return kinds[card.kind] + (card.enabled ? "" : " · 已隐藏");
  }

  function timeRange(card) {
    return [card.start, card.end].map(seconds => clipStamp(seconds)).join(" – ");
  }

  function drawCard(current, card, expanded) {
    const box = node("details", undefined, "explain-card");
    box.open = expanded;
    box.dataset.cardId = card.id;
    const titleRow = node("summary");
    const heading = node("strong");
    const type = node("span");
    const time = node("small");
    const edit = node("div", undefined, "explain-card-fields");
    const range = node("div", undefined, "explain-times");
    const controls = node("div", undefined, "explain-card-actions");
    titleRow.append(type, heading, time);

    const kind = field(edit, "图解类型", "select", "");
    for (const [value, name] of Object.entries(kinds)) option(kind, name, value);
    kind.value = card.kind;
    const title = field(edit, "标题", "input", "", card.title, "text");
    title.maxLength = 44;
    title.required = true;
    const items = field(edit, "图解内容 · 每行一项，最多四项", "textarea", "", card.items.join("\n"));
    items.rows = 3;
    items.required = true;

    const start = field(range, "入点（原片秒数）", "input", "", card.start, "number");
    const end = field(range, "出点（原片秒数）", "input", "", card.end, "number");
    for (const input of [start, end]) {
      input.step = "any";
      input.min = "0";
      input.max = String(current.duration);
      input.required = true;
    }
    const updateLabel = () => {
      heading.textContent = card.title.trim() || "待填写标题";
      type.textContent = descriptionFor(card);
      time.textContent = Number.isFinite(card.start) && Number.isFinite(card.end) ? timeRange(card) : "";
    };
    const bindField = (input, change) => {
      input.addEventListener("input", () => {
        change();
        input.removeAttribute("aria-invalid");
        updateLabel();
        markDirty(current);
      });
    };
    bindField(kind, () => { card.kind = kind.value; });
    bindField(title, () => { card.title = title.value; });
    bindField(items, () => { card.items = items.value.split("\n"); });
    bindField(start, () => { card.start = start.valueAsNumber; });
    bindField(end, () => { card.end = end.valueAsNumber; });

    const enabled = field(controls, "导出时显示", "input", "", undefined, "checkbox");
    enabled.parentElement.className = "check";
    enabled.checked = card.enabled;
    bindField(enabled, () => { card.enabled = enabled.checked; });
    const seek = node("button", "定位原片");
    seek.type = "button";
    seek.addEventListener("click", () => sourcePreview(current, card.source?.start ?? card.start));
    const remove = node("button", "移除");
    remove.type = "button";
    remove.addEventListener("click", () => {
      current.cards = current.cards.filter(item => item !== card);
      box.remove();
      if (!current.cards.length) drawCards(current);
      drawSuggestions(current);
      markDirty(current);
      addButton.focus();
    });
    controls.append(seek, remove);
    edit.append(range);
    if (card.source?.text) {
      const quote = node("blockquote", card.source.text);
      const source = node("div", undefined, "explain-source");
      source.append(node("small", "原片 · " + timeRange(card.source)), quote);
      edit.append(source);
    }
    edit.append(controls);
    box.append(titleRow, edit);
    updateLabel();
    return box;
  }

  function drawCards(current, openId) {
    cardsBox.replaceChildren();
    $("videoExplainCount").textContent = String(current.cards.filter(card => card.enabled).length);
    if (!current.cards.length) {
      cardsBox.append(node("p", "从建议中选择，或手动添加。", "explain-empty"));
      return;
    }
    for (const card of current.cards) cardsBox.append(drawCard(current, card, card.id === openId));
  }

  function drawSuggestions(current) {
    suggestionsBox.replaceChildren();
    if (!current.suggestions.length) {
      const text = current.suggested ? "没有找到可用的图解建议。" :
        current.hasSubtitles ? "从原片字幕提取图解建议。" : "原片暂无字幕。可手动添加图解。";
      suggestionsBox.append(node("p", text, "explain-empty"));
      return;
    }
    for (const card of current.suggestions) {
      const suggestion = node("div", undefined, "explain-suggestion");
      const header = node("div", undefined, "explain-suggestion-head");
      header.append(node("strong", card.title), node("small", kinds[card.kind] + " · " + timeRange(card)));
      const list = node("ul");
      for (const item of card.items) list.append(node("li", item));
      suggestion.append(header, list);
      if (card.source?.text) suggestion.append(node("blockquote", card.source.text));
      const tools = node("div", undefined, "explain-card-actions");
      const alreadyAdded = current.cards.some(item => item.id === card.id ||
        (item.kind === card.kind && item.start === card.start && item.end === card.end && item.title === card.title));
      const insert = node("button", alreadyAdded ? "已插入" : "插入图解");
      insert.type = "button";
      insert.disabled = alreadyAdded;
      insert.addEventListener("click", () => addCard(current, {...card, items:[...card.items], enabled:true}));
      const seek = node("button", "定位原片");
      seek.type = "button";
      seek.addEventListener("click", () => sourcePreview(current, card.source?.start ?? card.start));
      tools.append(insert, seek);
      suggestion.append(tools);
      suggestionsBox.append(suggestion);
    }
  }

  function addCard(current, card) {
    current.cards.push(card);
    if (current.cards.length === 1) cardsBox.replaceChildren();
    const entry = drawCard(current, card, true);
    cardsBox.append(entry);
    drawSuggestions(current);
    markDirty(current);
    entry.querySelector("input[type=text]").focus();
  }

  function readEdits(current) {
    const rows = [...cardsBox.querySelectorAll(".explain-card")];
    return current.cards.map((card, index) => {
      const title = card.title.trim();
      const items = card.items.map(item => item.trim()).filter(Boolean);
      const checks = [
        [title.length > 0 && [...title].length <= 44, "input[type=text]", "图解标题需要 1–44 字。"],
        [items.length >= 1 && items.length <= 4 && items.every(item => [...item].length <= 56),
          "textarea", "每张图解需要 1–4 项，每项最多 56 字。"],
        [Number.isFinite(card.start) && card.start >= 0 && card.start < current.duration,
          ".explain-times input", "请输入原片范围内的入点。"],
        [Number.isFinite(card.end) && card.end - card.start >= .399999 && card.end <= current.duration + .001,
          ".explain-times label:last-child input", "图解至少显示 0.4 秒。出点需在原片范围内。"],
      ];
      const invalid = checks.find(([valid]) => !valid);
      if (invalid) {
        rows[index].open = true;
        const field = rows[index].querySelector(invalid[1]);
        field.setAttribute("aria-invalid","true");
        field.focus();
        throw Error(invalid[2]);
      }
      return {id:card.id, enabled:card.enabled, kind:card.kind, title, items, start:card.start, end:card.end,
        ...(card.source ? {source:card.source} : {})};
    });
  }

  async function load(current) {
    await request(current, "load", "正在读取项目图解…", async () => {
      const result = await api(current.url);
      if (!active(current)) return;
      fromServer(current, result);
      current.loaded = true;
      drawCards(current);
      drawSuggestions(current);
      feedback("");
    });
  }

  openButton.addEventListener("click", () => {
    if (!p?.source?.file || busy) return;
    stopSample();
    session = {
      project:p.id, file:p.source.file, duration:Number(p.source.duration),
      hasSubtitles:!!p.rows?.length, url:path("/explain"), loaded:false,
      cards:[], suggestions:[], suggested:false, dirty:false, seekTicket:0,
    };
    cardsBox.replaceChildren();
    suggestionsBox.replaceChildren();
    $("videoExplainCount").textContent = "";
    music.value = "none";
    preview.open = false;
    dialog.showModal();
    $("videoExplainTitle").focus();
    void load(session);
  });

  function closeDialog() {
    if (session?.operation === "save") return;
    if (session?.dirty && !confirm("图解或配乐尚未保存。关闭并放弃改动？")) return;
    dialog.close();
  }

  closeButton.addEventListener("click", closeDialog);
  dialog.addEventListener("cancel", event => {
    event.preventDefault();
    closeDialog();
  });
  dialog.addEventListener("close", () => {
    if (dialog.open) return;
    stopSample();
    setPlayer(player, "");
    session = null;
    openButton.focus({preventScroll:true});
  });
  preview.addEventListener("toggle", () => {
    if (!preview.open) player.pause();
    if (preview.open && session && active(session) && !player.hasAttribute("src")) {
      setPlayer(player, path("/asset/" + encodeURIComponent(session.file)));
    }
  });
  retryButton.addEventListener("click", () => { if (session) void load(session); });
  music.addEventListener("change", () => {
    stopSample();
    if (session) markDirty(session);
  });
  addButton.addEventListener("click", () => {
    const current = session;
    if (!current || !active(current)) return;
    const endSafeStart = Math.max(0, current.duration - Math.min(3,current.duration));
    const start = Math.round(Math.min($("clipOriginal").currentTime || 0, endSafeStart)*1000)/1000;
    addCard(current, {id:crypto.randomUUID(),kind:"data",title:"",items:[],start,
      end:Math.min(current.duration,start+3),enabled:true,source:null});
  });
  suggestButton.addEventListener("click", () => {
    const current = session;
    if (!current || !current.hasSubtitles) return;
    void request(current, "suggest", "正在从原片字幕找图解线索…", async () => {
      const result = await api(current.url, {operation:"suggest",source:current.file});
      if (!active(current)) return;
      verifySource(current, result);
      current.suggested = true;
      current.suggestions = tidyCards(result.suggestions);
      drawSuggestions(current);
      feedback(current.suggestions.length ? "找到 "+current.suggestions.length+" 条建议。选择后可修改。" : "没有找到可用的图解建议。");
    });
  });
  saveButton.addEventListener("click", () => {
    const current = session;
    if (!current || !active(current)) return;
    let cards;
    try {
      cards = readEdits(current);
    } catch (error) {
      feedback(error.message, "error");
      return;
    }
    void request(current, "save", "正在保存图解和配乐…", async () => {
      const result = await api(current.url, {operation:"save",source:current.file,cards,music:music.value});
      if (!active(current)) return;
      fromServer(current, result);
      current.dirty = false;
      drawCards(current);
      drawSuggestions(current);
      feedback("已保存。可回到剪辑，导出竖屏短片。", "success");
    });
  });
})();
