"""Portrait video rendering. Source footage and generated speech have separate timelines."""
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
import os
import re
import subprocess
import tempfile

from PIL import ImageFont
import media
from caption_alignment import ROOT
import cv2

WIDTH, HEIGHT, FPS = 720,1280,25
cv2.setNumThreads(2)


@lru_cache(maxsize=12)
def font(size, bold=False):
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    candidates = (ROOT / "fonts" / "NotoSansCJKsc-Regular.otf",
                  windows / ("msyhbd.ttc" if bold else "msyh.ttc"),
                  Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"))
    for path in candidates:
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    raise ValueError("请安装 Noto Sans CJK SC 或微软雅黑后再导出。")


CAPTION_TERMS = re.compile(
    r"[0-9]+(?:[,，][0-9]{3})*(?:\.[0-9]+)?(?:\s*(?:square (?:feet|meters|metres)|平方(?:米|英尺)|ft²|m²|%|％|万元|公里|岁))?"
    r"|[A-Za-z]+(?:[’'-][A-Za-z0-9]+)*|.", re.I
)


def wrap(text, size, width, *, keep_terms=False):
    lines, line = [], ""
    face = font(size,True)
    for word in (CAPTION_TERMS.findall(text) if keep_terms else re.findall(r"[A-Za-z0-9]+|.",text)):
        # Long identifiers must also fit within the portrait safe area.
        pieces = list(word) if face.getlength(word)>width else [word]
        for piece in pieces:
            if line and face.getlength(line+piece)>width:
                lines.append(line.strip())
                line = ""
            line += piece
    return lines+[line.strip()] if line.strip() else lines


def ass_caption_text(text):
    return text.replace("\\", "＼").replace("{", "｛").replace("}", "｝").replace("\n", " ")


def paired_caption(text, translation, width):
    """Lay out the source and translation independently within the same ASS event."""
    lines = []
    for value, size, color in ((text, 36, r"\1c&HFFFFFF&"), (translation, 32, r"\1c&HFFDDB8&")):
        clean = ass_caption_text(value)
        wrapped = wrap(clean, size, width, keep_terms=True)
        while len(wrapped) > 2 and size > 24:
            size -= 1
            wrapped = wrap(clean, size, width, keep_terms=True)
        lines.append(r"{\fs" + str(size) + color + "}" + r"\N".join(wrapped))
    return r"\N".join(lines)


def make_subtitles(folder, cues):
    media.srt_out(cues,folder/"captions.srt")
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 2
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
"""
    bottom = 152
    header += f"Style: Caption,Microsoft YaHei,45,&H00F5FAF9,&H00FFFFFF,&H001D211D,&H60141515,-1,0,0,0,100,100,0,0,1,2.5,0,2,48,62,{bottom},1\n"
    header += "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
    def stamp(t):
        n = max(0,round(t*100))
        return f"{n//360000}:{n//6000%60:02}:{n//100%60:02}.{n%100:02}"
    for cue in cues:
        if cue.get("translation"):
            text = paired_caption(cue["text"], cue["translation"], 590)
        else:
            text = r"\N".join(wrap(ass_caption_text(cue["text"]), 45, 590))
        header += f"Dialogue: 0,{stamp(cue['start'])},{stamp(cue['end'])},Caption,,0,0,0,,{text}\n"
    (folder/"caption.ass").write_text(header,encoding="utf-8-sig")


@contextmanager
def encoder(folder, audio_args, *, audio_filter=None):
    args = [media.FF,"-y","-hide_banner","-loglevel","error","-f","rawvideo","-pixel_format","bgr24",
            "-video_size","720x1280","-framerate",str(FPS),"-i","pipe:0",*map(str,audio_args),
            "-map","0:v:0","-map","1:a:0?","-vf","ass=caption.ass","-c:v","libx264","-threads","3",
            "-preset","veryfast","-crf","19","-pix_fmt","yuv420p","-c:a","aac","-b:a","160k",
            "-movflags","+faststart"]
    if audio_filter:
        args.extend(("-af", audio_filter))
    args.append("short.mp4")
    with tempfile.TemporaryFile() as errors:
        proc = subprocess.Popen(args,cwd=folder,stdin=subprocess.PIPE,stderr=errors,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            yield proc.stdin
            proc.stdin.close()
            if proc.wait(timeout=90):
                raise OSError("ffmpeg")
        except (BrokenPipeError,OSError) as err:
            errors.seek(0)
            raise ValueError("竖屏编码失败："+errors.read(1400).decode("utf8","replace")) from err
        finally:
            if proc.poll() is None:proc.kill()
            proc.wait()
            if not proc.stdin.closed:proc.stdin.close()
