"""Local CPU fallback for source-language transcription with whisper.cpp."""

import json
from pathlib import Path
import re
import subprocess
import tempfile

import media


def paths(pack):
    root = pack / "whisper-cpp"
    executable = root / "runtime" / "Release" / "whisper-cli.exe"
    if not executable.is_file():
        executable = root / "runtime" / "whisper-cli.exe"
    model = root / "ggml-tiny-q5_1.bin"
    return (executable, model) if executable.is_file() and model.is_file() else None


def opening_language(source, runtime):
    executable, model = runtime
    with tempfile.TemporaryDirectory(prefix=".whisper-language-", dir=Path(source).parent) as workspace:
        wav = Path(workspace) / "opening.wav"
        try:
            media.ff(["-y", "-loglevel", "error", "-i", source, "-t", "30", "-vn", "-ar", "16000", "-ac", "1", wav])
            result = subprocess.run([str(executable), "-m", str(model), "-f", str(wav), "-t", "3", "-ng", "-dl"],
                                    capture_output=True, timeout=25, cwd=executable.parent,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        detected = re.search(rb"auto-detected language: ([a-z-]+) \(p = (\d+(?:\.\d+)?)\)", result.stderr)
        if result.returncode == 0 and detected and float(detected[2]) >= .8:
            return detected[1].decode("ascii")
    return None


def transcribe(source, duration, report, language, runtime):
    executable, model = runtime
    report("正在准备本地多语音轨")
    with tempfile.TemporaryDirectory(prefix=".whisper-", dir=Path(source).parent) as workspace:
        wav = Path(workspace) / "audio.wav"
        output = Path(workspace) / "transcript"
        media.ff(["-y", "-loglevel", "error", "-i", source, "-vn", "-ar", "16000", "-ac", "1", wav])
        report("本机 Whisper 正在识别原声")
        try:
            process = subprocess.run([str(executable), "-m", str(model), "-f", str(wav), "-l", language,
                                      "-t", "4", "-ng", "-oj", "-of", str(output)],
                                     capture_output=True, timeout=max(120, duration * 2), cwd=executable.parent,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if process.returncode:
                raise ValueError("本机 Whisper 无法识别此音轨。请检查原声语言，或导入原声的 SRT 字幕。")
            data = json.loads(output.with_suffix(".json").read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError, subprocess.TimeoutExpired):
            raise ValueError("本机 Whisper 未能生成有效的原声字幕。") from None
        detected = (data.get("result") or {}).get("language", "") if language == "auto" else language
        cues = []
        for segment in data.get("transcription", []):
            span = segment.get("offsets", {})
            start, end = span.get("from"), span.get("to")
            text = segment.get("text", "").strip()
            if type(start) is int and type(end) is int and 0 <= start < min(end, duration * 1000) and text:
                cue = dict(start=start / 1000, end=min(duration, end / 1000), text=text)
                if detected in ("zh", "en", "es", "fr", "ja", "de"):
                    cue["source_language"] = detected
                cues.append(cue)
        report("本机多语转录已完成")
        return cues
