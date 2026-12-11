"""Local media operations. Subtitle times are seconds on the source timeline."""
import json
import hashlib
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import uuid

import imageio_ffmpeg
import numpy as np

FF = imageio_ffmpeg.get_ffmpeg_exe()
MODEL_ROOT = Path(os.environ.get("SHOTBENCH_MODELS") or Path(__file__).resolve().parent / "models")
_recognizer = None
_llm = None
_model_lock = threading.Lock()


def ff(args, *, cwd=None, timeout=1800):
    p = subprocess.run([FF, "-hide_banner", "-nostdin", *map(str, args)], cwd=cwd,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=timeout,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    msg = p.stderr.decode("utf8", "replace")
    if p.returncode:
        raise ValueError("视频处理失败：" + msg[-950:])
    return msg


def inspect_video(path):
    p = subprocess.run([FF, "-hide_banner", "-i", str(path)], capture_output=True,
                       timeout=25, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    log = p.stderr.decode("utf8", "replace")
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", log)
    if not m or not re.search(r"Stream #.*Video:", log):
        raise ValueError("无法读取视频。请导出为可播放的 MP4 或 MOV 后重试。")
    duration = int(m[1])*3600 + int(m[2])*60 + float(m[3])
    if not 0.2 <= duration <= 7200:
        raise ValueError("单个视频支持 0.2 秒至 2 小时。")
    return {"duration": duration, "audio": bool(re.search(r"Stream #.*Audio:", log))}


def clock(sec):
    ms = max(0, round(sec*1000))
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"


def subtitle_language(text):
    han = len(re.findall(r"[\u3400-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if han and han * 3 >= latin:
        return "zh"
    if latin:
        return "en"
    return None


def parse_srt(raw, duration, *, bilingual=False):
    text = raw.decode("utf-8-sig")
    blocks = re.split(r"\n\s*\n", text.replace("\r", "").strip())
    pat = r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
    result = []
    for block in blocks:
        m = re.search(pat + r"\s*-->\s*" + pat + r"[^\n]*\n(.+)", block, re.S)
        if not m:
            continue
        def t(a):
            return int(m[a])*3600 + int(m[a+1])*60 + int(m[a+2]) + int(m[a+3])/1000
        a,b = t(1), min(duration,t(5))
        body = re.sub(r"<[^>]+>", "", m[9])
        line = body.replace("\n", " ").strip()
        if a < b and line:
            cue = dict(start=a, end=b, text=line)
            if bilingual:
                lines = body.strip().splitlines()
                languages = [subtitle_language(part) for part in lines]
                first = languages[0]
                split = next((i for i, lang in enumerate(languages) if lang != first), len(lines))
                if first and split < len(lines) and languages[split] and len(set(languages[split:])) == 1:
                    cue.update(text=" ".join(part.strip() for part in lines[:split]),
                               translation=" ".join(part.strip() for part in lines[split:]))
                    import subtitle_local

                    left = subtitle_local.language(cue["text"])
                    right = subtitle_local.language(cue["translation"])
                    if {left, right} == {"zh", "en"}:
                        cue["subtitle_tracks"] = {left: cue["text"], right: cue["translation"]}
            result.append(cue)
    if not result:
        raise ValueError("字幕需为 UTF-8 SRT，且至少有一条时间轴落在原片内。")
    return sorted(result, key=lambda x:x["start"])


def transcribe(path, meta, report, *, language=None):
    if not meta["audio"]:
        return []
    global _recognizer
    segments = []
    rate = 16000
    window = 16 * rate
    # Keep the undecoded tail in memory so the quiet-boundary rule is identical to the WAV path.
    carry = b""
    pos = 0
    whisper = None
    if language is not None:
        import subtitle_local

        paths = subtitle_local.whisper_paths()
        if paths:
            import sherpa_onnx

            whisper = sherpa_onnx.OfflineRecognizer.from_whisper(
                *(str(file) for file in paths), language="" if language == "auto" else language,
                task="transcribe", num_threads=3, enable_token_timestamps=True)
        else:
            import whisper_cpp

            if language in ("auto", "es", "fr", "de") and (runtime := whisper_cpp.paths(subtitle_local.PACK)):
                if language == "auto" and all((MODEL_ROOT/"sensevoice-small-int8"/name).is_file()
                                              for name in ("model.int8.onnx", "tokens.txt")):
                    report("正在判断原声语言")
                    if whisper_cpp.opening_language(path, runtime) == "zh":
                        language = "zh"
                        report("检测到中文，正在使用本机中文转录")
                if language != "zh":
                    return whisper_cpp.transcribe(path, meta["duration"], report, language, runtime)
            if language not in ("auto", "zh", "en", "ja"):
                raise ValueError("请安装短剪离线多语转录组件，或导入这段原声的 SRT 字幕。")
    args = [FF,"-nostdin","-loglevel","error","-i",str(path),"-vn","-ar",str(rate),"-ac","1","-f","s16le","pipe:1"]
    with tempfile.TemporaryFile(dir=path.parent) as error_log:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=error_log,
                                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            while True:
                raw = carry + proc.stdout.read(window*2-len(carry))
                if not raw:break
                data = np.frombuffer(raw,dtype="<i2").astype(np.float32)/32768
                count = len(data)
                if count == window:
                    tail = data[10*rate:].reshape(-1,1600)
                    count = 10*rate + (int(np.argmin(np.mean(tail**2,axis=1)))+1)*1600
                carry = raw[2*count:]
                samples = data[:count]
                if np.mean(samples**2) > 0.000003:
                    if whisper is None and _recognizer is None:
                        import sherpa_onnx
                        model = MODEL_ROOT/"sensevoice-small-int8"
                        with _model_lock:
                            if _recognizer is None:
                                _recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                                    model=str(model/"model.int8.onnx"), tokens=str(model/"tokens.txt"),
                                    num_threads=3, language="auto", use_itn=True)
                    recognizer = whisper or _recognizer
                    stream = recognizer.create_stream()
                    stream.accept_waveform(16000,samples)
                    recognizer.decode_stream(stream)
                    result=stream.result
                    s = re.sub(r"<\|.*?\|>","",result.text).strip()
                    start, end = pos / rate, min(meta["duration"], (pos + count) / rate)
                    if s and start < end:
                        times = [max(start, min(end, round(start + t, 3))) for t in result.timestamps]
                        row = dict(start=start, end=end, text=s, tokens=list(result.tokens), times=times)
                        if language is not None:
                            detected = str(getattr(result, "lang", "")).strip("<|>")
                            pinned = language if language != "auto" else detected
                            if pinned in subtitle_local.LANGUAGES:
                                row["source_language"] = pinned
                        segments.append(row)
                pos += count
                report(f"本地转录 {min(100,round(pos/(meta['duration']*rate)*100))}%")
            if proc.wait():
                error_log.seek(0)
                raise ValueError("音轨解码失败：" + error_log.read(600).decode("utf8","replace"))
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    return segments


def opening_hint(text):
    """A suggested shootable structure based on a visible cue in the first caption."""
    cues=[
        (r"[？?]|为什么|怎么|怎样|如何|\b(why|how|what if)\b","先提出问题","先用自己的现象提出一个观众能看见的问题，再演示一个变化，最后用实拍回答。"),
        (r"结果|最后发现|先看|看这个|\b(result|watch this|look at)\b","先展示结果","先给观众看你自己的结果，再回到起点，复现造成差异的一个动作。"),
        (r"对比|但是|反而|相比|\b(but|versus|instead|compared)\b","先给对比","同一机位展示两种状态，指出唯一改变的条件，再展示可观察的差异。"),
        (r"第一步|首先|步骤|\b(first step|step one|start by)\b","先给步骤","先交代想完成的事，保留一个关键动作，用自己的成品收尾。")]
    for pattern,label,plan in cues:
        if re.search(pattern,text,re.I):return {"label":label,"plan":plan}
    return {"label":"开场待判断","plan":""}


def candidates(rows, duration):
    if not rows:
        return []
    groups = []
    for i,first in enumerate(rows):
        end = first["end"]
        lines = [first["text"]]
        for index in range(i+1,len(rows)):
            nxt = rows[index]
            if end-first["start"]>=36 or nxt["start"]-end>5 or nxt["end"]-first["start"]>55: break
            end = max(end,nxt["end"])
            lines.append(nxt["text"])
        txt = " ".join(lines)
        folded = txt.lower()
        score = sum(k in folded for k in ("为什么","因为","对比","但是","怎样","试","发现","结果","how","because","but","why","result"))
        score += min(len(txt),220)/150 - abs(end-first["start"]-30)/70
        groups.append((score,dict(start=first["start"],end=min(end,duration),text=txt,
                                  title=re.split(r"[。！？?!\n]",first["text"])[0][:52] or first["text"][:52])))
    chosen=[]
    for _,item in sorted(groups,key=lambda t:-t[0]):
        if all(min(item["end"],s["end"])-max(item["start"],s["start"]) < .35*min(item["end"]-item["start"],s["end"]-s["start"]) for s in chosen):
            chosen.append(item)
        if len(chosen)==5: break
    return sorted(chosen,key=lambda x:x["start"])


def local_writer():
    global _llm
    from llama_cpp import Llama
    with _model_lock:
        if _llm is None:
            _llm=Llama(model_path=str(MODEL_ROOT/"writer"/"qwen2.5-1.5b-instruct-q4_k_m.gguf"),
                       n_ctx=3072,n_threads=4,verbose=False)
    return _llm


def draft_plan(idea, resources, seconds, ai=True):
    if ai:
        writer=local_writer()
        prompt=("你是实拍短片编导。只使用用户提供的人物、设备与场地，写4条可以用手机执行的镜头。"
                "吸收选题，换用用户自己的示范和例子，不复制参考片台词。不编造测试结果。"
                "输出JSON对象，shots数组，每项包含action（具体可见动作）和line（新的中文口播）。")
        reply=writer.create_chat_completion(messages=[{"role":"system","content":prompt},
            {"role":"user","content":f"参考选题：{idea[:600]}\n我的拍摄条件：{resources[:400]}\n总时长：{seconds}秒"}],
            response_format={"type":"json_object"},max_tokens=700,temperature=.35)
        items=json.loads(reply["choices"][0]["message"]["content"]).get("shots",[])
        if not 2<=len(items)<=8 or any(not isinstance(s,dict) or not isinstance(s.get("action"),str) or not s["action"].strip() for s in items):
            raise ValueError("本地模型输出格式不完整，可重试或选择快速草案。")
    else:
        subject=idea.split("。")[0][:55]
        items=[{"action":f"展示你要回答的问题：{subject}。拍一条观众能看清现象的近景。","line":"先看这个现象。"},
               {"action":f"用现有条件（{resources[:100]}）记录原始状态，固定机位。","line":"这是改变之前的样子。"},
               {"action":"只改变一个条件，保持距离和角度，再拍一次。","line":"现在只改这一项，我们再看一次。"},
               {"action":"把两次实拍并列，指出看得见的差别，补录自己的结论。","line":"我的实际观察是……"}]
    return [dict(action=s["action"][:800],line=str(s.get("line",""))[:600],
                 seconds=seconds//len(items)+(i<seconds%len(items))) for i,s in enumerate(items)]


def srt_out(rows,path):
    blocks = []
    for i, row in enumerate(rows, 1):
        text = row["text"]
        if row.get("translation"):
            text += "\n" + row["translation"]
        blocks.append(f'{i}\n{clock(row["start"])} --> {clock(row["end"])}\n{text}')
    path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")


SEGMENT_CACHE_BYTES = 384 * 1024**2
FREE_RESERVE = 512 * 1024**2


def cache_path(cache_dir, path, start, seconds, has_audio, style):
    # Uploads have immutable unique paths. Increment the recipe when encoder settings change.
    stat = path.stat()
    key = ["h264-aac-25fps-v1", Path(FF).name, str(path.resolve()), stat.st_mtime_ns, stat.st_size,
           f"{start:.3f}", f"{seconds:.3f}", has_audio, style]
    return cache_dir / (hashlib.sha256(json.dumps(key).encode()).hexdigest() + ".mp4")


def link_or_copy(src, dest):
    try:
        os.link(src, dest)
    except OSError:
        shutil.copyfile(src, dest)


def trim_cache(directory):
    files = sorted(directory.glob("*.mp4"), key=lambda p: p.stat().st_mtime_ns)
    entries = [(path, path.stat().st_size) for path in files]
    excess = max(sum(size for _, size in entries) - SEGMENT_CACHE_BYTES,
                 FREE_RESERVE - shutil.disk_usage(directory).free)
    for path, size in entries:
        if excess <= 0:
            break
        path.unlink(missing_ok=True)
        excess -= size


def render(parts, folder, captions, style, cache_dir=None):
    """Reuse normalized takes across edits. Captions and shot order belong to each export."""
    folder.mkdir(parents=True,exist_ok=False)
    hits = 0
    if cache_dir is not None:
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            trim_cache(cache_dir)
        except OSError:
            cache_dir = None
    target="1280:720" if style=="wide" else "720:1280"
    geom=(f"scale={target}:force_original_aspect_ratio=increase,crop={target}" if style=="crop"
          else f"scale={target}:force_original_aspect_ratio=decrease,pad={target}:(ow-iw)/2:(oh-ih)/2:color=0x161b20")
    for i,(path,start,seconds,has_audio) in enumerate(parts):
        take = folder / f"take{i}.mp4"
        cached = cache_path(cache_dir, path, start, seconds, has_audio, style) if cache_dir else None
        if cached is not None and cached.is_file():
            try:
                os.utime(cached, None)
                link_or_copy(cached, take)
                hits += 1
                continue
            except OSError:
                take.unlink(missing_ok=True)
        args=["-y","-loglevel","error","-threads","2","-ss",f"{start:.3f}","-i",path]
        if not has_audio: args+=["-f","lavfi","-i","anullsrc=r=48000:cl=stereo"]
        args+=["-t",f"{seconds:.3f}","-map","0:v:0","-map","0:a:0" if has_audio else "1:a:0",
               "-vf",geom+",setsar=1,fps=25,format=yuv420p","-af","aresample=48000,apad",
               "-c:v","libx264","-threads","2","-preset","veryfast","-crf","22","-c:a","aac","-ar","48000","-ac","2",take]
        ff(args)
        if cached is not None and take.stat().st_size <= SEGMENT_CACHE_BYTES:
            tmp = cached.with_suffix("." + uuid.uuid4().hex + ".tmp")
            try:
                if shutil.disk_usage(cache_dir).free > FREE_RESERVE + take.stat().st_size:
                    link_or_copy(take, tmp)
                    os.replace(tmp, cached)
                    trim_cache(cache_dir)
            except OSError:
                pass  # The finished export is usable even if the optional cache is unavailable.
            finally:
                tmp.unlink(missing_ok=True)
    (folder/"list.txt").write_text("".join(f"file 'take{i}.mp4'\n" for i in range(len(parts))),encoding="ascii")
    ff(["-y","-loglevel","error","-f","concat","-safe","1","-i","list.txt","-c","copy","-movflags","+faststart","short.mp4"],cwd=folder)
    srt_out(captions,folder/"captions.srt")
    for p in folder.glob("take*.mp4"): p.unlink()
    (folder/"list.txt").unlink()
    return {"reused": hits, "parts": len(parts)}
