import json
from importlib.util import find_spec
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from datetime import datetime, timezone
from urllib.parse import urlparse,parse_qs

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
import media
import visual
import shooting_design
import clip_story
import youtube_download
import subtitle_local
import backing_music
import clip_model_profiles
import clip_model_provider
import clip_model_selection
import field_cut
import lossless_trim
import subtitle_translation
import video_explain
from desktop_runtime import data_directory, listen_port

ROOT=Path(__file__).resolve().parent
DATA=data_directory(ROOT)
DATA.mkdir(parents=True, exist_ok=True)
DB=DATA/"studio.sqlite"
guard=threading.RLock()
pool=ThreadPoolExecutor(max_workers=1)
tasks={}
busy=set()
PORT=listen_port()
ORIGIN=f"http://127.0.0.1:{PORT}"
LOCALHOST_ORIGIN=f"http://localhost:{PORT}"
VERSION="0.9.18"
LOSSLESS_TYPES={"lossless.mp4":"video/mp4","lossless.mkv":"video/x-matroska"}
app=FastAPI(title="短剪 CutTalk",docs_url=None,redoc_url=None,openapi_url=None)
with closing(sqlite3.connect(DB)) as db, db:
    db.execute("create table if not exists projects(id text primary key, body text not null)")
app.mount("/ui",StaticFiles(directory=ROOT/"ui"),name="ui")


@app.middleware("http")
async def local_only(req,call_next):
    if (not req.client or req.client.host not in ("127.0.0.1", "::1")
            or req.headers.get("host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")):
        return JSONResponse({"detail":"仅本机访问"},403)
    if req.method not in ("GET","HEAD","OPTIONS") and (req.headers.get("origin") not in (None,ORIGIN,LOCALHOST_ORIGIN) or req.headers.get("x-shotbench")!="local"):
        return JSONResponse({"detail":"请从短剪工作台发起操作"},403)
    response = await call_next(req)
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


@app.exception_handler(ValueError)
async def invalid(_,e): return JSONResponse({"detail":str(e)},400)


def uid(): return uuid.uuid4().hex
def now(): return datetime.now(timezone.utc).isoformat()
def get(pid):
    with sqlite3.connect(DB) as db: row=db.execute("select body from projects where id=?",(pid,)).fetchone()
    if not row: raise HTTPException(404,"项目不存在")
    return json.loads(row[0])

def save(p, *, export=None):
    if export is not None:
        lossless = export.get("mode") == "lossless"
        filename = export["filename"] if lossless else "short.mp4"
        artifact = DATA / p["id"] / export["id"] / filename
        if not artifact.is_file() or artifact.stat().st_size == 0:
            raise ValueError("视频未生成，请重新导出。")
        p.setdefault("lossless_exports" if lossless else "exports", []).insert(0, export)
    with sqlite3.connect(DB) as db:
        db.execute("insert or replace into projects values(?,?)",(p["id"],json.dumps(p,ensure_ascii=False)))


def checkfree(pid):
    if pid in busy: raise ValueError("项目正在处理，完成后再修改。")

def work(pid,label,fn):
    with guard:
        get(pid);checkfree(pid)
        jid=uid();busy.add(pid); tasks[jid]={"state":"running","label":label,"pid":pid}
    def report(msg, *, current=None, total=None):
        update = {"label": msg}
        if current is not None and total:
            update["progress"] = {"current": current, "total": total}
        with guard:
            tasks[jid].update(update)
    def run():
        outcome = {"state": "error", "label": "任务已中断。"}
        try:
            result=fn(report)
            outcome = {"state": "done", "label": "完成", "result": result}
        except Exception as e:
            outcome["label"] = str(e)[:1100] or type(e).__name__
        finally:
            with guard:
                busy.discard(pid)
                tasks[jid].update(outcome)
    try:
        pool.submit(run)
    except BaseException:
        with guard:
            busy.discard(pid)
            tasks.pop(jid, None)
        raise
    return {"job":jid}

def short(value,n=180):
    if not isinstance(value,str): raise ValueError("请填写文字。")
    return value.strip()[:n]

def vid(value):
    value=short(value,300)
    if re.fullmatch(r"[A-Za-z0-9_-]{11}",value): return value
    u=urlparse(value)
    if u.hostname in ("youtube.com","www.youtube.com","m.youtube.com","youtu.be"):
        v=parse_qs(u.query).get("v",[""])[0] if u.path=="/watch" else u.path.rstrip("/").split("/")[-1]
        if re.fullmatch(r"[A-Za-z0-9_-]{11}",v): return v
    raise ValueError("请输入有效的 YouTube 视频 ID 或链接。")

async def copy_upload(f,folder,suffix,cap):
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/(uid()+suffix)
    total=0
    try:
        with path.open("wb") as out:
            while part:=await f.read(1024*1024):
                total+=len(part)
                if total>cap or shutil.disk_usage(folder).free<230*1024**2: raise ValueError("文件过大或磁盘容量不足。")
                out.write(part)
        return path
    except BaseException:
        path.unlink(missing_ok=True);raise
    finally: await f.close()

def item(f,meta,name):return dict(file=f.name,name=name[:180],**meta)
def fresh(title):
    return dict(id=uid(),title=title,created=now(),source=None,rows=[],ideas=[],shots=[],exports=[],experiment={"hypothesis":"","arms":{},"samples":[]},idea="",resources="")

def discard_index(pid, info):
    folder = (info or {}).get("folder", "")
    if re.fullmatch(r"visual-[0-9a-f]{32}", folder):
        directory = (DATA/pid/folder).resolve()
        if directory.parent == (DATA/pid).resolve() and directory.is_dir():
            shutil.rmtree(directory, ignore_errors=True)

def index_video(pid, path, duration, report):
    folder = "visual-" + uid()
    try:
        return visual.build(path, duration, DATA/pid/folder, report)
    except Exception:
        discard_index(pid, {"folder":folder})
        raise

@app.get("/")
def index():return FileResponse(ROOT/"ui"/"index.html")
@app.get("/api/status")
def status():
    return dict(version=VERSION, edition="community", demo=True, clip_subtitle_translation=True,
                export_reveal=hasattr(os, "startfile"),
                clip_model_local=clip_model_provider.local_paths() is not None,
                optional_tools={"story_model": find_spec("llama_cpp") is not None
                                and Path(os.environ.get("CUTTALK_STORY_MODEL") or clip_model_provider.DEFAULT_MODEL).is_file()})


@app.get("/api/clip-models")
def clip_models():
    component = subtitle_local.status()
    return dict(clip_model_profiles.describe(DATA), clip_subtitle_translation=True,
                subtitle_local_available=subtitle_translation.local_model_paths() is not None,
                subtitle_asr_available=component["asr"], subtitle_offline_available=component["translation"],
                subtitle_offline_languages=component["translation_languages"])


@app.post("/api/clip-models/{provider}/test")
def test_clip_model(provider: str, d: dict):
    config = clip_model_profiles.resolve(DATA, {**d, "provider": provider, "use_saved": True}, probe=True)
    return clip_model_provider.probe(config)


@app.post("/api/clip-models/{provider}/save")
def save_clip_model(provider: str, d: dict):
    state = clip_model_profiles.save(DATA, provider, d)
    return {"ok": True, "profile": state["profiles"][provider]}


@app.post("/api/clip-models/{provider}/forget")
def forget_clip_model(provider: str):
    clip_model_profiles.forget(DATA, provider)
    return {"ok": True}


@app.get("/api/projects")
def projects():
    with closing(sqlite3.connect(DB)) as db:
        rows=db.execute(f"select body from projects order by rowid desc").fetchall()
    return sorted([{"id":p["id"],"title":p["title"]} for (body,) in rows for p in [json.loads(body)]],key=lambda k:k["title"])

@app.get("/api/performance")
def performance():
    history=DATA/"performance.jsonl"
    if not history.exists():return {"runs":[]}
    records=[]
    with history.open("rb") as file:
        file.seek(max(0,history.stat().st_size-65536))
        for line in file:
            try:records.append(json.loads(line))
            except (ValueError,UnicodeError):continue
    if not records:return {"runs":[]}
    last=records[-1]
    same=[r for r in records if (r.get("fixture"),r.get("host"))==(last.get("fixture"),last.get("host"))]
    public=("date","label","runs","medians","asr_cold_s","visual_s","query_s","slower_stages","same_outputs")
    return {"runs":[{k:r[k] for k in public if k in r} for r in same[-2:]]}
@app.post("/api/projects")
def create(d:dict):
    title=short(d.get("title",""),90)
    if not title:raise ValueError("请填写项目名称。")
    p=fresh(title)
    p["idea"]=short(d.get("idea",""),900)
    p["resources"]=short(d.get("resources",""),500)
    save(p);return p
@app.get("/api/p/{pid}")
def project(pid:str):
    p=get(pid)
    for c in p["ideas"]:
        first=next((r["text"] for r in p["rows"] if abs(r["start"]-c["start"])<.02),c["title"])
        c.update(opening=media.opening_hint(first),evidence=first)
    p["job"]=next((j for j,t in tasks.copy().items() if t["pid"]==pid and t["state"]=="running"),None)
    return p
@app.get("/api/jobs/{jid}")
def job(jid:str):
    with guard:
        if jid not in tasks:
            raise HTTPException(404,"任务已结束或服务已重启，请刷新项目。")
        return dict(tasks[jid])

@app.post("/api/p/{pid}/source")
async def source(pid:str,video:UploadFile=File(...),subtitle:UploadFile|None=File(None),
                 subtitle_translation_file:UploadFile|None=File(None,alias="subtitle_translation"),
                 source_language: str|None=Form(None),
                 analyze_visual:bool=Form(True)):
    get(pid);checkfree(pid)
    if source_language not in (None, "auto", *subtitle_local.LANGUAGES):
        raise ValueError("请选择支持的原声语言。")
    cap = 4 * 1024**2
    raw = await subtitle.read(cap + 1) if subtitle else b""
    second = await subtitle_translation_file.read(cap + 1) if subtitle_translation_file else b""
    if len(raw) > cap or len(second) > cap:
        raise ValueError("每份字幕最多 4 MiB。")
    if second and not raw:
        raise ValueError("导入译文 SRT 时，请同时提供原文 SRT。")
    name=video.filename or "video";f=await copy_upload(video,DATA/pid,".media",1500*1024**2)
    def process(report):
        index = None
        try:
            started = time.perf_counter()
            meta=media.inspect_video(f)
            rows=media.parse_srt(raw,meta["duration"],bilingual=not second) if raw else media.transcribe(
                f, meta, report, language=source_language)
            if second:
                rows = subtitle_translation.align_tracks(rows, media.parse_srt(second, meta["duration"]))
            subtitle_translation.tag_source(rows, source_language)
            speech_elapsed = time.perf_counter()-started
            problem = ""
            if analyze_visual:
                try:
                    index = index_video(pid, f, meta["duration"], report)
                except Exception as exc:
                    problem = "画面预览生成失败，可在原片中重试：" + str(exc)[:160]
            p=get(pid)
            old_index = p.get("visual")
            obsolete=[s["take"] for s in p["shots"] if s.get("take")]
            if p.get("source"):obsolete.append(p["source"])
            p.update(source=item(f,meta,name),rows=rows,ideas=media.candidates(rows,meta["duration"]),shots=[],idea="",
                     visual=index, visual_error=problem, speech_s=round(speech_elapsed,3),clips=None)
            p.pop("explainer", None)
            save(p)
            discard_index(pid,old_index)
            for old in obsolete:
                try:(DATA/pid/old["file"]).unlink(missing_ok=True)
                except OSError:pass
        except BaseException:
            discard_index(pid,index)
            f.unlink(missing_ok=True);raise
    try:return work(pid,"读取原片和字幕",process)
    except BaseException:f.unlink(missing_ok=True);raise


def subtitle_clip(project, clip_id):
    return next((clip for clip in (project.get("clips") or {}).get("items", []) if clip["id"] == clip_id), None)


EXPLAIN_KINDS = {"data", "flow", "timeline", "relationship", "space", "emotion"}
EXPLAIN_MUSIC = backing_music.MUSIC_PRESETS
EXPLAIN_LIMIT = 18


def explain_plan(project):
    plan = project.get("explainer") or {}
    source = project.get("source")
    source_id = source["file"] if source else None
    if plan.get("source") != source_id:
        plan = {}
    return {"source": source_id, "cards": plan.get("cards", []), "music": plan.get("music", "none")}


def explanation_window(start, end, duration, *, minimum=0):
    if (type(start) not in (int, float) or type(end) not in (int, float)
            or not 0 <= start < end <= duration + .03
            or min(end, duration) - start < minimum):
        raise ValueError("请填写原片内有效的图解起止时间。")
    return round(start, 3), round(min(end, duration), 3)


def explanation_text(value, limit):
    if not isinstance(value, str):
        raise ValueError("请填写图解文字。")
    line = re.sub(r"\s+", " ", value).strip()
    if not 1 <= len(line) <= limit:
        raise ValueError(f"图解文字需要 1–{limit} 个字符。")
    return line


def checked_explanation(cards, project):
    if not isinstance(cards, list) or len(cards) > EXPLAIN_LIMIT:
        raise ValueError(f"每个项目最多保存 {EXPLAIN_LIMIT} 张图解。")
    duration = project["source"]["duration"]
    validated = []
    ids = set()
    for card in cards:
        if not isinstance(card, dict) or not isinstance(card.get("kind"), str) or card["kind"] not in EXPLAIN_KINDS:
            raise ValueError("请选择图解的类型。")
        uid_card = card.get("id") or uid()
        if not isinstance(uid_card, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", uid_card) or uid_card in ids:
            raise ValueError("图解编号无效或重复。请重新载入项目。")
        ids.add(uid_card)
        start, stop = explanation_window(card.get("start"), card.get("end"), duration, minimum=.4)
        enabled = card.get("enabled", True)
        items = card.get("items")
        if type(enabled) is not bool or not isinstance(items, list) or not 1 <= len(items) <= 4:
            raise ValueError("每张图解需要 1–4 条内容。")
        source = card.get("source")
        if source is None:
            evidence_start, evidence_end = start, stop
        else:
            if not isinstance(source, dict):
                raise ValueError("图解的原片依据无效。")
            evidence_start, evidence_end = explanation_window(source.get("start"), source.get("end"), duration)
        texts = (row["text"] for row in project["rows"]
                 if row["start"] < evidence_end and evidence_start < row["end"])
        evidence = "\n".join(texts)[:620]
        validated.append({"id": uid_card, "kind": card["kind"], "title": explanation_text(card.get("title"), 44),
                          "items": [explanation_text(value, 56) for value in items], "enabled": enabled,
                          "start": start, "end": stop,
                          "source": {"start": evidence_start, "end": evidence_end, "text": evidence}})
    return validated


@app.get("/api/p/{pid}/explain")
def read_explanation(pid: str):
    return explain_plan(get(pid))


@app.get("/api/explain/music/{preset}.wav")
def preview_explanation_music(preset: str):
    if preset == "none" or preset not in EXPLAIN_MUSIC:
        raise HTTPException(404, "这首配乐不可用。")
    return Response(backing_music.music_preview(preset), media_type="audio/wav")


@app.post("/api/p/{pid}/explain")
def edit_explanation(pid: str, payload: dict):
    operation = payload.get("operation")
    with guard:
        project = get(pid)
        source = project.get("source")
        if not source:
            raise ValueError("请先导入一段原片。")
        if payload.get("source", source["file"]) != source["file"]:
            raise HTTPException(409, "原片已更换。请重新打开图解面板。")
        plan = explain_plan(project)
        if operation == "save":
            checkfree(pid)
            music = payload.get("music", plan["music"])
            if not isinstance(music, str) or music not in EXPLAIN_MUSIC:
                raise ValueError("请选择可用的配乐。")
            plan.update(cards=checked_explanation(payload.get("cards", plan["cards"]), project), music=music)
            project["explainer"] = plan
            save(project)
            return plan
    if operation == "suggest":
        begin = payload.get("start")
        end = payload.get("end")
        if begin is not None or end is not None:
            begin, end = explanation_window(begin if begin is not None else 0,
                                            end if end is not None else source["duration"], source["duration"])
        return {**plan, "suggestions": video_explain.suggest(project["rows"], start=begin, end=end)}
    raise ValueError("请选择生成或保存图解。")


@app.get("/api/p/{pid}/clips/{clip_id}/subtitle-cues")
def read_clip_subtitles(pid: str, clip_id: str):
    from clip_render import clip_cues

    project = get(pid)
    clip = subtitle_clip(project, clip_id)
    if not project["source"] or clip is None:
        raise HTTPException(404, "短片不存在。")
    cues = clip_cues(project["rows"], clip, for_translation=True)
    for cue in cues:
        cue["source_language"] = subtitle_translation.source_language(cue)
        cue["subtitle_tracks"] = subtitle_translation.cue_tracks(cue)
    return {"source": project["source"]["file"], "cues": [cue for cue in cues if cue["source_language"]]}


@app.post("/api/p/{pid}/clips/{clip_id}/subtitle-cues")
def save_clip_subtitle(pid: str, clip_id: str, d: dict):
    from clip_render import clip_cues

    value = " ".join(short(d.get("translation", ""), 1200).split())
    if not value:
        raise ValueError("请填写译文。")
    with guard:
        checkfree(pid)
        project = get(pid)
        clip = subtitle_clip(project, clip_id)
        if not project["source"] or project["source"]["file"] != d.get("source") or clip is None:
            raise ValueError("短片或原片已变更，请重新打开字幕。")
        cues = clip_cues(project["rows"], clip, for_translation=True)
        cue = next((line for line in cues if line["key"] == d.get("key")), None)
        if not cue:
            raise ValueError("原句或剪辑已变化，请重新打开字幕。")
        language = subtitle_translation.source_language(cue)
        target = d.get("lang", "en" if language == "zh" else "zh")
        if target not in subtitle_local.TARGETS or target == language or media.subtitle_language(value) != target:
            raise ValueError("请填写与原句配对的另一种语言。")
        numbers = subtitle_translation.numbers(cue["text"], language)
        if numbers and numbers != subtitle_translation.numbers(value, target):
            raise ValueError("译文数字与原句不同。请核对数字，如需更正原文请先在字幕页校对原句。")
        tracks = {**subtitle_translation.cue_tracks(cue), target: value}
        clip.setdefault("subtitle_translations", {})[cue["key"]] = {
            lang: text for lang, text in tracks.items() if lang != language}
        cue["subtitle_tracks"] = tracks
        if language in subtitle_local.TARGETS:
            cue["translation"] = value
        total, pending = subtitle_translation.missing_clip_cues(cues)
        clip["subtitle_coverage"] = dict(total=total, missing=len(pending))
        save(project)
        return {"coverage": clip["subtitle_coverage"], "cue": cue}


@app.post("/api/p/{pid}/subtitle-translation")
def translate_subtitles(pid: str, d: dict):
    choice = d.get("model", {"provider": "offline"} if subtitle_local.status()["translation"] else {"provider": "local"})
    offline = isinstance(choice, dict) and choice.get("provider") == "offline"
    paths = subtitle_translation.local_model_paths() if isinstance(choice, dict) and choice.get("provider") == "local" else None
    model = None if offline else {"paths": paths} if paths else clip_model_profiles.resolve(DATA, choice)
    from_second = d.get("from_second", 0)
    if type(from_second) not in (int, float) or not 0 <= from_second <= 7200:
        raise ValueError("原片播放位置无效。")
    clip_id = d.get("clip_id")
    if clip_id is not None and (not isinstance(clip_id, str) or not re.fullmatch(r"[0-9a-f]{32}",clip_id)):
        raise ValueError("请先保存一条短片。")

    def process(report):
        p = get(pid)
        if not p["source"] or not p["rows"]:
            raise ValueError("请先转录语音或导入原片字幕。")
        if clip_id:
            from clip_render import clip_cues

            clip = subtitle_clip(p, clip_id)
            if p["source"]["file"] != d.get("source") or clip is None:
                raise ValueError("短片或原片已变更，请刷新后再补译。")
            cues = clip_cues(p["rows"], clip, for_translation=True)
            total, pending = subtitle_translation.missing_clip_cues(cues)
            if not total:
                raise ValueError("这条短片没有可识别的中英对白。请导入字幕或调整片段。")
            clip["subtitle_coverage"] = dict(total=total, missing=len(pending))
            save(p)
        else:
            pending = list(subtitle_translation.untranslated(p["rows"], from_second))
            total = len(pending)
        if not pending:
            return {"translated": 0, "total": total, "remaining": 0}
        translated = 0
        to_translate = len(pending)
        report(f"正在翻译字幕 0 / {to_translate} 条")
        with (nullcontext() if offline else clip_model_provider.open_model(model)) as ask:
            for batch in subtitle_translation.batches(pending):
                if offline:
                    languages = ({cue["key"]: subtitle_translation.source_language(cue) for cue in cues} if clip_id else
                                 {index: subtitle_translation.source_language(row) for index, row in enumerate(p["rows"])})
                    texts = [subtitle_local.translate([text], languages.get(key) or subtitle_local.language(text), target)[0]
                             for key, _, text, target in batch]
                    if any(not value or (subtitle_translation.numbers(item[2], languages.get(item[0])) and
                           subtitle_translation.numbers(item[2], languages.get(item[0])) != subtitle_translation.numbers(value, item[3]))
                           for item, value in zip(batch, texts)):
                        raise ValueError("离线译文有空句或数字需校对，请检查原文后再补译。")
                else:
                    texts = subtitle_translation.translate_batch(ask, batch, translated + 1)
                with guard:
                    current = get(pid)
                    if clip_id:
                        clip = subtitle_clip(current, clip_id)
                        for (key, _, _, target), text in zip(batch, texts):
                            original = next(cue for cue in cues if cue["key"] == key)
                            tracks = subtitle_translation.cue_tracks(original)
                            tracks[target] = text
                            original["subtitle_tracks"] = tracks
                            clip.setdefault("subtitle_translations", {})[key] = tracks
                        clip["subtitle_coverage"]["missing"] -= len(batch)
                    else:
                        subtitle_translation.apply_batch(current["rows"], batch, texts)
                    save(current)
                translated += len(batch)
                report(f"正在翻译字幕 {translated} / {to_translate} 条")
        return {"translated": translated, "total": total, "remaining": 0}

    return work(pid, "准备中英双语字幕", process)


@app.get("/api/p/{pid}/asset/{key}")
def asset(pid:str,key:str):
    p=get(pid)
    allowed=[a for a in [p["source"],*(s.get("take") for s in p["shots"])] if a]
    a=next((x for x in allowed if x["file"]==key),None)
    if not a:raise HTTPException(404)
    return FileResponse(DATA/pid/key,media_type="video/mp4")


@app.post("/api/p/{pid}/youtube-source")
def youtube_source(pid:str,d:dict):
    video_id=vid(d.get("url",""))
    source_url="https://www.youtube.com/watch?v="+video_id
    def process(report):
        p=get(pid)
        if p["source"]:raise ValueError("请新建项目导入另一条视频。")
        folder=DATA/pid
        folder.mkdir(exist_ok=True)
        env=dict(os.environ,PYTHONIOENCODING="utf8")
        if find_spec("yt_dlp") is None:
            yt_root=ROOT/"data"/"temp"/"yt-tools"
            # Older source checkouts can still load a local development copy.
            if sys.flags.ignore_environment or not (yt_root/"yt_dlp"/"__main__.py").is_file():
                raise ValueError("当前 Python 环境缺少 YouTube 下载组件。可导入本地 MP4。")
            env["PYTHONPATH"]=str(yt_root)
        report("正在从 YouTube 读取公开原片")
        with tempfile.TemporaryDirectory(prefix="youtube-",dir=folder) as scratch:
            scratch=Path(scratch)
            args=[sys.executable,"-B","-m","yt_dlp","--ignore-config","--no-cache-dir","--no-playlist",
                  "--socket-timeout","15","--retries","1","--max-filesize","750M",
                  "-f","bv[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]",
                  "--write-info-json","-o",str(scratch/"source.%(ext)s"),*youtube_download.PROGRESS_ARGS]
            bundled_node=ROOT/"runtime"/"tools"/"node.exe"
            js=str(bundled_node) if bundled_node.is_file() else shutil.which("node")
            if js:args.extend(["--js-runtimes","node:"+js])
            # imageio bundles FFmpeg with a versioned name, so expose a temp ffmpeg.exe for yt-dlp.
            tool=scratch/"ffmpeg.exe"
            media.link_or_copy(Path(media.FF),tool)
            returncode,diagnostic=youtube_download.run([*args,"--ffmpeg-location",str(tool),"--",source_url],env,report)
            video=scratch/"source.mp4"
            if returncode or not video.is_file():
                if any(message in diagnostic for message in ("sign in", "login required", "private video", "members-only")):
                    raise ValueError("YouTube 要求登录或限制了该视频的访问。可导入你有权使用的本地 MP4。")
                if any(message in diagnostic for message in ("timed out", "getaddrinfo", "unable to download webpage", "network is unreachable")):
                    raise ValueError("短剪无法连接 YouTube。请确认当前网络可以访问，或导入本地 MP4。")
                raise ValueError("未能取得 YouTube 视频文件。请检查链接或网络，也可以导入本地 MP4。")
            report("正在读取下载的视频")
            meta=media.inspect_video(video)
            info=json.loads((scratch/"source.info.json").read_text("utf8"))
            if meta["audio"]:
                report("正在转录原声")
            rows=media.transcribe(video,meta,report,language="auto")
            subtitle_translation.tag_source(rows, "auto")
            dest=folder/(uid()+".media")
            video.replace(dest)
            try:
                p.update(source=dict(item(dest,meta,info.get("title") or video_id),url=source_url),
                         rows=rows,ideas=media.candidates(rows,meta["duration"]),clips=None)
                save(p)
            except Exception:
                dest.unlink(missing_ok=True)
                raise
    return work(pid,"准备导入公开视频",process)


CLIP_LAYOUTS={"auto","track","general","chart","action","split","screen","property"}
CLIP_CAPTIONS={"highlight","classic","off"}


def clip_fields(d,duration):
    raw=d.get("segments",[])
    if not isinstance(raw,list) or not 1<=len(raw)<=12:raise ValueError("每条短片须有 1–12 个片段。")
    segments=[]
    for row in raw:
        if not isinstance(row,dict):raise ValueError("片段格式无效。")
        a,b=row.get("start"),row.get("end")
        if (type(a) not in (float,int) or type(b) not in (float,int) or not
            (0<=a<b<=duration+.03 and b-a>=.2)):
            raise ValueError("请检查时间。每段须至少 0.2 秒，并落在原片以内。")
        role=row.get("role","")
        if role not in ("","hook","context","explain","end") or type(row.get("locked",False)) is not bool:
            raise ValueError("片段角色或锁定状态无效。")
        segments.append(dict(start=round(a,3),end=round(min(b,duration),3),role=role,
                             note=short(row.get("note",""),90),locked=row.get("locked",False)))
    if sum(s["end"]-s["start"] for s in segments)>180.001:
        raise ValueError("短片总时长须在 180 秒内。")
    layout,caption,placement=d.get("layout","auto"),d.get("caption","highlight"),d.get("placement","auto")
    if layout not in CLIP_LAYOUTS or caption not in CLIP_CAPTIONS or placement not in ("auto","upper","lower"):
        raise ValueError("请选择有效的构图、字幕及开场位置。")
    subtitle_mode = d.get("subtitle_mode", "auto")
    if subtitle_mode not in ("auto", "bilingual", "source"):
        raise ValueError("请选择有效的字幕语言模式。")
    edits=d.get("edits",{})
    if not isinstance(edits,dict) or len(edits)>400:raise ValueError("字幕修改过多或格式不正确。")
    if any(not re.fullmatch(r"\d{1,4}\.\d{3}",s) for s in edits):raise ValueError("字幕时间无效。")
    raw_facts=d.get("facts",[])
    if not isinstance(raw_facts,list) or len(raw_facts)>6:raise ValueError("每条短片最多 6 张重点卡。")
    facts=[]
    for row in raw_facts:
        if not isinstance(row,dict):raise ValueError("重点卡格式无效。")
        a,b=row.get("start"),row.get("end")
        if type(a) not in (float,int) or type(b) not in (float,int) or not (0<=a<b<=duration+.03):
            raise ValueError("请检查重点卡的原片时间。")
        if not any(min(b,s["end"])-max(a,s["start"])>=.2 for s in segments):
            continue
        label,value=short(row.get("label",""),38),short(row.get("value",""),36)
        if label and value:
            facts.append(dict(start=round(a,3),end=round(min(b,duration),3),label=label,value=value))
    return dict(segments=segments,title=short(d.get("title",""),90) or "新短片",hook=short(d.get("hook",""),70),
                edits={k:short(v,120) for k,v in edits.items()},layout=layout,caption=caption,placement=placement,facts=facts,
                subtitle_mode=subtitle_mode)


@app.post("/api/p/{pid}/clip-candidates")
def new_candidates(pid:str,d:dict):
    count,maximum=d.get("count",5),d.get("maximum",120)
    if type(count) is not int or not 3<=count<=10 or type(maximum) is not int or not 20<=maximum<=180:
        raise ValueError("候选数量须为 3–10，片长上限须为 20–180 秒。")
    focus=short(d.get("focus",""),120)
    mode = d.get("mode")
    if mode not in (None, "rules", "model"):
        raise ValueError("请选择有效的选段方式。")
    model = clip_model_profiles.resolve(DATA, d.get("model")) if mode == "model" else None
    def generate(report):
        p=get(pid);source=p["source"]
        if not source:raise ValueError("先导入视频。")
        if model is not None:
            if not any(row.get("text", "").strip() for row in p["rows"]):
                raise ValueError("原片没有可用转录。请导入字幕或完成转写后再用模型选段。")
            report("准备选段模型")
            with clip_model_provider.open_model(model) as ask:
                items = clip_model_selection.recommend(p["rows"],source["duration"],count,maximum,focus,ask,report)
            if not items:
                raise ValueError("模型未找到满足要求的片段。可调整主题或片长上限后重试。")
            method = "大模型选段 · 原句可回查"
        else:
            use_review = mode is None and d.get("ai", True)
            items,method=clip_story.recommend(p["rows"],source["duration"],count,maximum,report,use_review,focus)
        batch=p.get("clips") or dict(items=[])
        previous=batch["items"]
        from clip_review import refine
        report("按原声停顿细调候选切点")
        chosen = []
        for s in items:
            s["segments"]=refine(DATA/pid/source["file"],source,p["rows"],s["segments"],maximum,
                                 allow_unlabelled=model is not None)
            candidate = dict(clip_fields(s,source["duration"]),id=uid(),reason=s["reason"])
            if s.get("review_required"):
                candidate["review_required"] = True
            if model is not None and s.get("evidence"):
                candidate["evidence"] = s["evidence"]
            chosen.append(candidate)
        # Keep previous edits/exports. Replace untouched recommendations.
        kept=[s for s in previous if s.get("edited") or s.get("export") or s.get("production")]
        p["clips"]={**batch, "method": method, "items": kept+chosen}
        save(p)
    return work(pid,"正在查找完整段落",generate)


@app.post("/api/p/{pid}/clips/field-cut")
def plan_field_cut(pid: str, d: dict):
    preset = d.get("preset", "general")
    maximum = d.get("maximum", 60)
    focus = short(d.get("focus", ""), 120)
    if not isinstance(preset, str) or preset not in field_cut.PRESETS:
        raise ValueError("请选择房源带看或日常讲解。")
    if type(maximum) is not int or not 30 <= maximum <= 120:
        raise ValueError("成片目标时长须为 30–120 秒。")

    def generate(report):
        project = get(pid)
        source = project["source"]
        if not source or source["file"] != d.get("source"):
            raise ValueError("请重新载入你要剪辑的原片。")
        from clip_review import refine

        file = DATA / pid / source["file"]
        plan = field_cut.make_plan(file, source["duration"], project["rows"], preset, maximum, focus, report,
                                   audio=source["audio"])
        if plan["evidence"]:
            report("按原声停顿检查切点")
            adjusted = refine(file, source, project["rows"], plan["segments"], maximum, waveform_only=True)
            if all(left["end"] <= right["start"] for left, right in zip(adjusted, adjusted[1:])):
                plan["segments"] = adjusted
        fields = clip_fields(plan, source["duration"])
        plan["production"]["retained_duration"] = round(sum(s["end"] - s["start"] for s in fields["segments"]), 3)
        method = "实拍成片 · " + field_cut.PRESETS[preset]
        clip = dict(fields, id=uid(), reason=method, evidence=plan["evidence"], production=plan["production"])
        batch = project.get("clips") or dict(items=[])
        batch["items"] = [clip] + [item for item in batch["items"] if
                                   not item.get("production") or item.get("edited") or item.get("export")]
        batch["method"] = method
        project["clips"] = batch
        save(project)
        return clip

    return work(pid, "正在整理实拍成片", generate)


@app.post("/api/p/{pid}/clips/review")
def review_clip(pid:str,d:dict):
    from clip_review import seams
    def inspect(report):
        p=get(pid); source=p["source"]
        if not source or source["file"]!=d.get("source"):raise ValueError("原片已更换，请刷新后再检查。")
        clip=clip_fields(d,source["duration"])
        report("检查接缝前后的词和波形")
        return seams(DATA/pid/source["file"],source,p["rows"],clip["segments"])
    return work(pid,"正在检查接缝",inspect)


@app.post("/api/p/{pid}/clips/replace-segment")
def replace_clip_segment(pid:str,d:dict):
    p=get(pid);source=p["source"]
    if not source or source["file"]!=d.get("source"):raise ValueError("原片已更换，请刷新后再调整。")
    draft=clip_fields(d,source["duration"])
    index=d.get("index")
    if type(index) is not int or not 0<=index<len(draft["segments"]):
        raise ValueError("请选择要替换的片段。")
    return clip_story.replace_segment(p["rows"],source["duration"],draft["segments"],index,short(d.get("focus",""),120))


@app.post("/api/p/{pid}/clips/save")
def save_clip(pid:str,d:dict):
    with guard:
        checkfree(pid);p=get(pid)
        if not p["source"]:raise ValueError("先导入视频。")
        if d.get("source")!=p["source"]["file"]:raise ValueError("原片已更换。请刷新后再剪。")
        fields=clip_fields(d,p["source"]["duration"])
        batch=p.get("clips") or dict(method="手动选段",items=[])
        clip=next((s for s in batch["items"] if s["id"]==d.get("id")),None)
        if d.get("id") and not clip:raise ValueError("这条短片已更新，请刷新。")
        if clip is None:
            clip=dict(id=uid(),reason="手动选段")
            batch["items"].append(clip)
        cuts_changed = [(s["start"], s["end"]) for s in clip.get("segments", [])] != [
            (s["start"], s["end"]) for s in fields["segments"]]
        if "evidence" in clip and (cuts_changed or (not clip.get("production") and clip["title"] != fields["title"])):
            clip.pop("evidence")
        if cuts_changed and clip.get("production"):
            clip["production"].update(chapters=[], warnings=[], retained_duration=round(sum(
                segment["end"] - segment["start"] for segment in fields["segments"]), 3))
        cue_text_changed = fields["edits"] != clip.get("edits", {})
        if (cuts_changed or cue_text_changed) and clip.get("complete"):
            clip["complete"].update(chapters=[], takeaways=[], beats=[], complete=False, status="review",
                                    warnings=["已修改切点或字幕，请按新版本核对开头、论据和结尾。"])
        if "subtitle_mode" not in d:
            fields["subtitle_mode"] = clip.get("subtitle_mode", "auto")
        clip.update(fields,edited=True)
        if cuts_changed or cue_text_changed:
            clip.pop("subtitle_coverage", None)
            if clip.get("subtitle_translations"):
                from clip_render import clip_cues
                keys = {c["key"] for c in clip_cues(p["rows"], clip, for_translation=True)}
                clip["subtitle_translations"] = {key: text for key, text in clip["subtitle_translations"].items() if key in keys}
        p["clips"]=batch;save(p)
        return clip


def complete_explainer(project, clip):
    plan = explain_plan(project)
    if clip["complete"].get("music") is not None:
        plan["music"] = clip["complete"]["music"]
    if not clip["complete"].get("diagrams", True) or clip["complete"].get("visual_no_dialogue", False):
        return {**plan, "cards": []}
    # Only create graphics from words that actually appear in this final edit.
    rows = [{**row, "text": clip["edits"].get(f"{row['start']:.3f}", row["text"])}
            for row in project["rows"]]
    windows = [(segment["start"], segment["end"]) for segment in clip["segments"]]
    contained = [row for row in rows if any(begin - .025 <= row["start"] and row["end"] <= end + .025
                                             for begin, end in windows)]
    saved = [card for card in plan["cards"] if any(begin - .025 <= card["source"]["start"]
                                                   and card["source"]["end"] <= end + .025
                                                   for begin, end in windows)]
    generated = []
    for card in video_explain.suggest(contained, windows=windows):
        evidence = card["source"]
        if not any(prior["kind"] == card["kind"] and min(prior["source"]["end"], evidence["end"])
                   - max(prior["source"]["start"], evidence["start"]) > .25 for prior in saved):
            generated.append(card)
    return {**plan, "cards": [*saved, *generated]}


def render_saved_clip(project, clip, plan, report, progress):
    import clip_render
    import editorial_review

    directory = DATA / project["id"]
    source = project["source"]
    folder = directory / uid()
    folder.mkdir()
    try:
        started = time.perf_counter()
        stats = clip_render.render(directory / source["file"], source, project["rows"], clip, folder,
                                   report, progress=progress,
                                   explainer=plan if plan["cards"] or plan["music"] != "none" else None)
        result = dict(id=folder.name, mode="clip", framing=clip["layout"] if clip.get("complete") else "fit",
                      created=now(), clip=clip["id"],
                      title=clip["title"], elapsed_s=round(time.perf_counter() - started, 3),
                      **stats)
        result["editorial_review"] = editorial_review.build(clip, source, stats, clip_render.FPS)
        if stats.get("timeline_filename") == "timeline.json":
            timeline = folder / "timeline.json"
            descriptor = json.loads(timeline.read_text(encoding="utf-8"))
            descriptor["editorial_review"] = result["editorial_review"]
            timeline.write_text(json.dumps(descriptor,ensure_ascii=False,indent=2),encoding="utf-8")
        clip["export"] = result["id"]
        if clip.get("complete"):
            cards = stats.get("explainer", {}).get("inserted", [])
            clip["complete"]["diagram_count"] = len({card["id"] for card in cards})
        save(project, export=result)
    except BaseException:
        shutil.rmtree(folder)
        raise
    return result


@app.post("/api/p/{pid}/clips/complete")
def complete_clip(pid: str, data: dict):
    maximum = data.get("maximum", 90)
    framing = data.get("framing", "auto")
    style = data.get("style", "dynamic")
    subtitle_mode = data.get("subtitle_mode", "auto")
    diagrams = data.get("diagrams", True)
    music = data.get("music")
    visual_marks = data.get("visual_marks")
    visual_no_dialogue = data.get("visual_no_dialogue", False)
    focus = short(data.get("focus", ""), 120)
    if type(maximum) is not int or not 30 <= maximum <= 180:
        raise ValueError("成片时长上限须为 30–180 秒。")
    if framing not in tuple(CLIP_LAYOUTS) or style not in ("dynamic", "clean") or type(diagrams) is not bool:
        raise ValueError("请选择有效的构图、动效和图解选项。")
    if subtitle_mode not in ("auto", "bilingual", "source"):
        raise ValueError("请选择有效的字幕语言模式。")
    if music is not None and (not isinstance(music, str) or music not in EXPLAIN_MUSIC):
        raise ValueError("请选择可用的背景音乐。")
    if type(visual_no_dialogue) is not bool or visual_no_dialogue and visual_marks is None:
        raise ValueError("只有按镜头标记剪接时才能声明画面没有对白。")

    def perform(report):
        import clip_complete
        from clip_render import frame_count

        project = get(pid)
        source = project["source"]
        if not source or source["file"] != data.get("source"):
            raise ValueError("请重新载入你要剪辑的原片。")
        if visual_marks is not None:
            from clip_procedure import marked_plan

            planned = marked_plan(visual_marks,source["duration"],maximum)
        else:
            if not any(row.get("text", "").strip() for row in project["rows"]):
                raise ValueError("没有可用的转录。可以导入字幕，或在成片选项里标记目标、动作和结果。")
            planned = clip_complete.plan(project["rows"], source["duration"], maximum, focus=focus, report=report)
            from clip_review import refine

            report("检查切点附近的原声停顿")
            planned["segments"] = refine(DATA / pid / source["file"], source, project["rows"],
                                         planned["segments"], maximum, allow_unlabelled=True)
        coverage = planned["coverage"]
        begins_and_ends = [(part["start"],part["end"]) for part in planned["segments"]]
        speech = visual_marks is None or (not visual_no_dialogue and any(
            row["start"] < b and row["end"] > a and row.get("text", "").strip()
            for a, b in begins_and_ends for row in project["rows"]))
        fields = clip_fields({**planned, "layout": planned["layout"] if framing == "auto" else framing,
                              "subtitle_mode": subtitle_mode,
                              "caption": ("highlight" if style == "dynamic" else "classic") if speech else "off"},
                             source["duration"])
        detail = {**coverage, "budget": maximum, "warnings": planned.get("warnings", []), "style": style,
                  "diagrams": diagrams, "music": music}
        if visual_marks is not None:
            detail["visual_no_dialogue"] = not speech
        detail["chapters"] = [beat for beat in coverage.get("beats", [])]
        detail["takeaways"] = [entry["quote"] for entry in planned.get("takeaways", [])]
        if style == "dynamic" and coverage.get("topic"):
            fields["hook"] = coverage["topic"][:70].rstrip()
        clip = dict(fields, id=uid(), reason=planned["method"], evidence=planned["evidence"], complete=detail)
        batch = project.get("clips") or dict(items=[])
        project["clips"] = {**batch, "items": [clip, *batch["items"]], "complete_id": clip["id"]}
        if visual_marks is None and not detail["complete"]:
            save(project)
            return {"clip": clip["id"], "review_required": True}
        report("根据保留原句生成图解")
        plan = complete_explainer(project, clip)
        total = frame_count(clip["segments"])
        result = render_saved_clip(project, clip, plan, report, lambda current: report(
            "正在编码完整成片", current=min(current, total - 1), total=total))
        report("成片已导出", current=total, total=total)
        return result

    return work(pid, "正在规划完整成片", perform)


@app.post("/api/p/{pid}/clips/render")
def render_clips(pid:str,d:dict):
    ids=d.get("ids")
    if not isinstance(ids,list) or not 1<=len(ids)<=10 or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):
        raise ValueError("请选择 1–10 条短片。")
    def perform(report):
        import clip_render
        p=get(pid)
        lookup={s["id"]:s for s in (p.get("clips") or {}).get("items",[])}
        if not p["source"] or any(i not in lookup for i in ids):raise ValueError("短片已变化，请刷新。")
        source=p["source"];res=[]
        project_plan=explain_plan(p)
        frames = [clip_render.frame_count(lookup[i]["segments"]) for i in ids]
        total = sum(frames)
        completed = 0
        for n,(i,length) in enumerate(zip(ids,frames),1):
            s=lookup[i]
            plan=complete_explainer(p, s) if s.get("complete") else project_plan
            result=render_saved_clip(p, s, plan, lambda msg: report(f"{n}/{len(ids)} · {msg}"),
                                     lambda current: report(f"{n}/{len(ids)} · 正在编码短片",
                                                            current=completed + min(current,length-1), total=total))
            res.append(result)
            completed += length
            report(f"已导出 {n}/{len(ids)} 条", current=completed, total=total)
        return res
    return work(pid,"准备导出短片",perform)

def lossless_selection(pid, source, request):
    if not source or source["file"] != request.get("source"):
        raise ValueError("原片已更换，请重新核对截取范围。")
    start, end = request.get("start"), request.get("end")
    duration = source["duration"]
    if type(start) not in (int, float) or type(end) not in (int, float) or not 0 <= start < end <= duration + .03:
        raise ValueError("请选择原片内有效的截取范围。")
    if start >= duration:
        raise ValueError("截取起点须在原片结束前。")
    return DATA / pid / source["file"], start, min(end, duration)


@app.post("/api/p/{pid}/clips/lossless-preview")
def preview_lossless_clip(pid: str, d: dict):
    with guard:
        checkfree(pid)
        source = get(pid)["source"]
        path, start, end = lossless_selection(pid, source, d)
    plan = lossless_trim.plan_trim(path, start, end)
    with guard:
        checkfree(pid)
        current = get(pid)["source"]
        if not current or current["file"] != source["file"]:
            raise ValueError("原片已更换，请重新核对截取范围。")
    return dict(plan, filename="lossless" + plan["extension"])


@app.post("/api/p/{pid}/clips/lossless-export")
def export_lossless_clip(pid: str, d: dict):
    filename = d.get("filename")
    first, last = d.get("actual_start"), d.get("actual_end")
    if (
        not isinstance(filename, str) or filename not in LOSSLESS_TYPES
        or type(first) not in (int, float) or type(last) not in (int, float)
        or not 0 <= first < last < math.inf
    ):
        raise ValueError("请先核对关键帧和截取范围。")
    expected = dict(actual_start=first, actual_end=last, extension=Path(filename).suffix)

    def perform(report):
        p = get(pid)
        source = p["source"]
        path, start, end = lossless_selection(pid, source, d)
        project_folder = (DATA / pid).resolve()
        folder = project_folder / uid()
        folder.mkdir()
        try:
            report("正在复制原片的音视频轨道")
            started = time.perf_counter()
            stats = lossless_trim.render_trim(path, folder / filename, start, end, expected=expected)
            result = dict(
                stats, id=folder.name, mode="lossless", filename=filename, source=source["file"],
                title=source["name"], created=now(), elapsed_s=round(time.perf_counter()-started, 3),
                video_stream_copied=True,
            )
            save(p, export=result)
        except BaseException:
            if folder.resolve().parent == project_folder:
                shutil.rmtree(folder, ignore_errors=True)
            raise
        return result

    return work(pid, "准备无损截取", perform)


@app.post("/api/p/{pid}/visual")
def reindex(pid:str):
    def perform(report):
        p=get(pid)
        if not p["source"]:raise ValueError("请先导入参考原片。")
        old=p.get("visual")
        result=index_video(pid,DATA/pid/p["source"]["file"],p["source"]["duration"],report)
        if old and old.get("semantic") and not result.get("semantic"):
            discard_index(pid,result)
            raise ValueError(result["problem"])
        try:
            p.update(visual=result,visual_error="")
            save(p)
        except Exception:
            discard_index(pid,result)
            raise
        discard_index(pid,old)
    return work(pid,"读取现有原片",perform)

@app.get("/api/p/{pid}/visual/{folder}/{fid}")
def thumbnail(pid:str,folder:str,fid:str):
    info=get(pid).get("visual") or {}
    if folder!=info.get("folder") or fid not in {f["id"] for f in info.get("frames",[])}:
        raise HTTPException(404)
    return FileResponse(DATA/pid/folder/(fid+".jpg"),media_type="image/jpeg")

@app.post("/api/p/{pid}/visual/search")
def search_frames(pid:str,d:dict):
    query=short(d.get("query",""),160)
    if not query:raise ValueError("请输入要找的画面。")
    info=get(pid).get("visual") or {}
    return {"matches":visual.search(info,DATA/pid/info.get("folder",""),query)}


@app.get("/api/direction/sample")
def direction_sample():
    return shooting_design.SAMPLE


@app.post("/api/p/{pid}/direction")
def draft_direction(pid:str,d:dict):
    brief = shooting_design.read_brief(d)
    def generate(report):
        p = get(pid)
        if d.get("base") != (p.get("direction") or {}).get("key"):
            raise ValueError("拍法草案已在其他窗口更新，请刷新后重试。")
        design = shooting_design.make_design(brief)
        ref = d.get("reference")
        if ref is not None:
            if not isinstance(ref, dict):
                raise ValueError("参考选段无效，请重新选择。")
            source = p.get("source") or {}
            start, end = ref.get("start"), ref.get("end")
            if (not source or source["file"] != ref.get("file") or
                not all(type(v) in (int,float) and math.isfinite(v) for v in (start,end)) or
                not 0 <= start < end <= source["duration"] + .01):
                raise ValueError("参考原片或范围已改变，请重新选段。")
            design["reference"] = dict(file=source["file"], name=source["name"], start=start, end=end)
        if d.get("writer") == "local":
            report("本地编剧正在根据你的道具、观察目标和镜头时长改写开场")
            shooting_design.polish(design)
        design["key"] = uid()
        with guard:
            p = get(pid)
            p["direction"] = design
            save(p)
    return work(pid,"正在编排分镜",generate)


@app.post("/api/p/{pid}/direction/adopt")
def adopt_direction(pid:str,d:dict):
    with guard:
        checkfree(pid)
        p = get(pid)
        design = p.get("direction")
        if not design or d.get("key") != design["key"]:
            raise ValueError("拍法草案已改变，请刷新后使用最新草案。")
        if design.get("adopted"):
            return {"project":design["adopted"]}
        brief = design["brief"]
        target = fresh(brief["question"] + " · " + design["style_name"])
        target.update(idea=brief["question"], resources=brief["resources"],
                      shots=[dict(s,id=uid(),take=None,offset=0) for s in design["shots"]])
        design["adopted"] = target["id"]
        target["direction"] = design
        # Commit the destination and its pointer together, including on repeated clicks.
        with sqlite3.connect(DB) as db:
            db.executemany("insert or replace into projects values(?,?)",
                           [(v["id"],json.dumps(v,ensure_ascii=False)) for v in (p,target)])
        return {"project":target["id"]}


@app.get("/api/p/{pid}/direction/script.fountain")
def direction_script(pid:str):
    design = get(pid).get("direction")
    if not design:
        raise HTTPException(404,"请先生成分镜。")
    return Response(shooting_design.fountain(design), media_type="text/plain",
                    headers={"Content-Disposition":'attachment; filename="shooting-draft.fountain"'})


@app.post("/api/p/{pid}/plan")
def plan(pid:str,d:dict):
    idea=short(d.get("idea",""),900);res=short(d.get("resources",""),500)
    duration=int(d.get("seconds",35))
    if not idea or not res or not 10<=duration<=90: raise ValueError("请选定创意、填写现场条件，目标时长须为 10–90 秒。")
    def generate(report):
        p=get(pid)
        if any(s.get("take") for s in p["shots"]): raise ValueError("已有实拍素材。请编辑现有拍摄卡，或新建项目。")
        shots=media.draft_plan(idea,res,duration,ai=d.get("mode")=="ai")
        p.update(idea=idea,resources=res,shots=[dict(s,id=uid(),take=None,offset=0) for s in shots])
        save(p)
    return work(pid,"编写拍摄卡，首次载入本地模型可能需要几分钟",generate)

@app.post("/api/p/{pid}/shots")
def edit(pid:str,d:dict):
    with guard:
        checkfree(pid);p=get(pid)
        old={s["id"]:s for s in p["shots"]}; new=[]
        order=d.get("shots",[])
        if not order or len(order)>15:raise ValueError("需要 1 至 15 张卡。")
        seen=set()
        for s in order:
            k=s.get("id"); base=old.get(k)
            if not base or k in seen:raise ValueError("镜头列表过期，请刷新。")
            seen.add(k);sec=float(s["seconds"]);off=float(s.get("offset",0));act=short(s["action"],800)
            if not act or not 0.2<=sec<=90 or not 0<=off<=7200:raise ValueError("镜头描述或取用时间不正确。")
            new.append(dict(base,action=act,line=short(s.get("line",""),600),seconds=sec,offset=off))
        if set(old)!=seen:raise ValueError("拍摄卡已变更，请刷新。")
        p["shots"]=new;save(p)
    return {"ok":True}

@app.post("/api/p/{pid}/take/{sid}")
async def take(pid:str,sid:str,video:UploadFile=File(...)):
    checkfree(pid);p=get(pid)
    if not any(s["id"]==sid for s in p["shots"]):raise HTTPException(404)
    name=video.filename or "take"
    f=await copy_upload(video,DATA/pid,".media",1024**3)
    try:
        meta=media.inspect_video(f)
        with guard:
            checkfree(pid);p=get(pid);shot=next((s for s in p["shots"] if s["id"]==sid),None)
            if not shot:raise ValueError("镜头已变更，请刷新。")
            old=shot.get("take");shot.update(take=item(f,meta,name),offset=0);save(p)
            if old:(DATA/pid/old["file"]).unlink(missing_ok=True)
    except BaseException:f.unlink(missing_ok=True);raise
    return {"ok":True}


@app.post("/api/p/{pid}/render")
def export(pid:str,d:dict):
    def render(report):
        p=get(pid);parts=[];subs=[];folder=DATA/pid/uid(); mode=d.get("mode")
        frame=d.get("framing")
        if frame not in ("fit","crop","wide"):raise ValueError("请选择画幅。")
        if mode=="reference":
            a=p["source"];start=float(d["start"]);end=float(d["end"])
            limit=7200 if frame=="wide" else 180
            if not a or not 0<=start<end<=a["duration"]+.01 or not .2<=end-start<=limit:
                raise ValueError(f"请选定 0.2–{limit} 秒的有效片段。")
            parts=[(DATA/pid/a["file"],start,end-start,a["audio"])]
            rows = p["rows"]
            if any(r.get("phrase_translations") for r in rows):
                from clip_selection import phrases
                rows = list(phrases(rows))
            subs=[dict(r,start=max(0,r["start"]-start),end=min(end,r["end"])-start) for r in rows if r["end"]>start and r["start"]<end]
        elif mode in ("remake","control"):
            if not p["shots"]: raise ValueError("请先生成拍摄卡。")
            order=list(p["shots"])
            if mode=="control":
                if len(order)<2: raise ValueError("对照版至少需要两个镜头。")
                order[0],order[1]=order[1],order[0]
            offset=0
            for s in order:
                i=p["shots"].index(s)+1
                a=s.get("take")
                if not a:raise ValueError(f"缺镜头 {i}：请先上传对应实拍。")
                sec=s["seconds"];start=s.get("offset",0)
                if start+sec>a["duration"]+.06:raise ValueError(f"镜头 {i} 长度不足，请缩短取用时长或补拍。")
                parts.append((DATA/pid/a["file"],start,sec,a["audio"]))
                if s["line"]:subs.append(dict(start=offset,end=offset+sec,text=s["line"]))
                offset+=sec
        else:raise ValueError("未知导出类型。")
        try:
            started=time.perf_counter()
            stats=media.render(parts,folder,subs,frame,cache_dir=DATA/"segment-cache" if mode in ("remake","control") else None)
            p=get(pid);record=dict(id=folder.name,mode=mode,framing=frame,created=now(),duration=round(sum(x[2] for x in parts),2))
            record.update(stats,elapsed_s=round(time.perf_counter()-started,3))
            save(p, export=record)
            return record
        except BaseException:
            if folder.resolve().parent==(DATA/pid).resolve() and folder.is_dir():shutil.rmtree(folder)
            raise
    return work(pid,"正在合成竖屏 MP4",render)

@app.post("/api/p/{pid}/portrait")
def portrait_export(pid:str,d:dict):
    mode=d.get("mode")
    if mode != "track":raise ValueError("未知的竖屏模式。")
    def perform(report):
        import reframe
        p=get(pid);folder=DATA/pid/uid();folder.mkdir(parents=True)
        initial=time.perf_counter()
        try:
            source=p["source"]
            begin,end=float(d.get("start",0)),float(d.get("end",0))
            if not source or not 0<=begin<end<=source["duration"]+.01 or not .2<=end-begin<=180:
                raise ValueError("请选择原片中 0.2 至 180 秒的片段。")
            subtitle=d.get("subtitle")
            if subtitle is not None:
                if not isinstance(subtitle,str) or len(subtitle)>120000:
                    raise ValueError("选段字幕文件过大或格式不正确。")
                subtitle=media.parse_srt(subtitle.encode("utf8"),end-begin,bilingual=True)
            info=reframe.render(DATA/pid/source["file"],p["rows"],begin,end,folder,report,source["audio"],subtitle)
            out=dict(id=folder.name,mode=mode,created=now(),elapsed_s=round(time.perf_counter()-initial,2),**info)
            with guard:
                p=get(pid)
                save(p, export=out)
            return out
        except BaseException:
            if folder.resolve().parent==(DATA/pid).resolve():shutil.rmtree(folder,ignore_errors=True)
            raise
    return work(pid,"准备竖屏工作台",perform)


@app.get("/api/p/{pid}/export/{eid}/{name}")
def downloadable(pid:str,eid:str,name:str,download:bool=False):
    p=get(pid)
    if name in LOSSLESS_TYPES and any(
        item["id"] == eid and item["filename"] == name for item in p.get("lossless_exports", [])
    ):
        media_type = LOSSLESS_TYPES[name]
    elif name in ("short.mp4", "captions.srt") and any(item["id"] == eid for item in p["exports"]):
        media_type = "video/mp4" if name.endswith(".mp4") else "application/x-subrip"
    elif name in ("captions.zh.srt", "captions.en.srt") and any(
            item["id"] == eid and name in item.get("subtitle_files", {}).values() for item in p["exports"]):
        media_type = "application/x-subrip"
    elif name == "timeline.json" and any(item["id"] == eid and item.get("timeline_filename") == name
                                          for item in p["exports"]):
        media_type = "application/json"
    else:
        raise HTTPException(404)
    artifact = DATA / pid / eid / name
    if not artifact.is_file():
        raise HTTPException(404)
    return FileResponse(artifact, filename=name if download else None, media_type=media_type)


@app.post("/api/p/{pid}/export/{eid}/reveal")
def reveal_export(pid: str, eid: str):
    if not hasattr(os, "startfile"):
        raise HTTPException(404, "当前平台不支持打开成片文件夹。")
    project = get(pid)
    filename = next((item["filename"] for item in project.get("lossless_exports", []) if item["id"] == eid), None)
    if filename is None and any(item["id"] == eid for item in project["exports"]):
        filename = "short.mp4"
    if filename not in (*LOSSLESS_TYPES, "short.mp4"):
        raise HTTPException(404, "找不到这次导出的成片。")
    root = DATA.resolve()
    project_folder = (root / pid).resolve()
    folder = (project_folder / eid).resolve()
    artifact = (folder / filename).resolve()
    if project_folder.parent != root or folder.parent != project_folder or artifact.parent != folder or not artifact.is_file():
        raise HTTPException(404, "成片文件已移走或删除。")
    try:
        os.startfile(str(folder))
    except OSError as error:
        raise HTTPException(500, "Windows 无法打开成片文件夹。") from error
    return {"opened": True}


@app.post("/api/demo")
def demo():
    from demo_assets import populate
    return populate()

def arm_name(d):
    arm=d.get("arm")
    if arm not in ("A","B"):raise ValueError("请选择实验组或对照组。")
    return arm

@app.post("/api/p/{pid}/experiment")
def experiment(pid:str,d:dict):
    with guard:
        checkfree(pid);p=get(pid);exp=p["experiment"]
        a,b=[vid(d[k]) if d.get(k) else "" for k in ("A","B")]
        if a and a==b:raise ValueError("两组必须是不同视频。")
        for arm,v in [("A",a),("B",b)]:
            if any(s["arm"]==arm for s in exp["samples"]) and v!=exp["arms"].get(arm,""):
                raise ValueError("已有数据的视频不能替换。请新建项目开展下一组实验。")
        ref=short(d.get("reference_url",""),400)
        if ref and urlparse(ref).scheme not in ("http","https"):raise ValueError("参考地址应以 https:// 或 http:// 开头。")
        metric=d.get("primary",exp.get("primary","average_seconds"))
        if metric not in ("average_seconds","engaged","views"):raise ValueError("请选择有效指标。")
        if exp["samples"] and metric!=exp.get("primary","average_seconds"):raise ValueError("已有记录，请保留事先设定的主指标。")
        exp.update(reference_url=ref,primary=metric,hypothesis=short(d.get("hypothesis",""),600),arms={"A":a,"B":b});save(p)
    return {"ok":True}

def sample(p,arm,window,views,source,age,engaged=None,avg=None):
    exp=p["experiment"]
    if not exp["arms"].get(arm):raise ValueError("请先保存该组的 YouTube 视频链接。")
    if window not in (24,72,168):raise ValueError("请选择支持的片龄。")
    if views<0 or (engaged is not None and engaged<0) or (avg is not None and (not math.isfinite(avg) or avg<0)):
        raise ValueError("指标必须为非负数。")
    if any(x["arm"]==arm and x["window"]==window for x in exp["samples"]):raise ValueError("该组片龄已有记录。")
    exp["samples"].append(dict(arm=arm,window=window,views=views,engaged=engaged,average_seconds=avg,source=source,age=round(age,2),time=now()))
    save(p)

@app.post("/api/p/{pid}/sample")
def record(pid:str,d:dict):
    if d.get("method", "manual") != "manual":
        raise ValueError("仅支持手动记录，请核对对应片龄的数据。")
    with guard:
        checkfree(pid);p=get(pid);arm=arm_name(d);w=int(d["window"])
        if not d.get("confirm"):raise ValueError("请确认使用 Studio 对应片龄的累计数据。")
        engaged=int(d["engaged"]) if d.get("engaged") not in (None,"") else None
        average=float(d["average"]) if d.get("average") not in (None,"") else None
        prior=next((s for s in p["experiment"]["samples"] if s["arm"]==arm and s["window"]==w),None)
        if prior:
            provided={k:v for k,v in {"engaged":engaged,"average_seconds":average}.items() if v is not None}
            if not provided or any(not math.isfinite(v) or v<0 or prior.get(k) is not None for k,v in provided.items()):
                raise ValueError("该片龄已有记录，仅能补填尚未记录的有效观看或平均观看秒数。")
            if d.get("views") not in (None,"") and int(d["views"])!=prior["views"]:
                raise ValueError("已有的累计播放量不能修改。补录其他指标时请留空播放量。")
            prior.update(provided);prior["supplement"]="Studio 手录";save(p)
        else:
            if d.get("views") in (None,""):raise ValueError("首次记录请填写累计播放量。")
            sample(p,arm,w,int(d["views"]),"Studio 手录",w,engaged,average)
    return {"ok":True}
