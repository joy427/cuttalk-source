"""Install optional desktop examples and render the original commute example."""

from functools import lru_cache
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont

import media
from desktop_runtime import data_directory


ROOT = Path(__file__).resolve().parent
DEST = data_directory(ROOT) / "examples" / "commute"
REVISION = "commute-v1"
CLIP_DEST = ROOT / "demo" / "gapminder"
CLIP_REVISION = "gapminder-income-life-v1"
CLIP_TITLE = "收入与预期寿命有什么关系？"
DUR, FPS = 3, 20
TITLE = "三次通勤，平均多久？"
TITLES = [TITLE, "先求总时间", "再除以次数", "平均每次 18 分钟"]
LINES = ["记录三次通勤时间", "三次合计 54 分钟", "用总时间除以 3", "平均每次 18 分钟"]
DESC = ["显示三次独立记录。", "把三次的时间相加。", "把总时间除以记录次数。", "画出 18 分钟的平均线。"]
VALUES = (12, 18, 24)
PAPER = "#f7f4e9"
INK = "#171a2d"
BLUE = "#2e48d7"
YELLOW = "#ffde56"
RULE = "#d9d6c7"
MUTED = "#52556b"


@lru_cache(maxsize=16)
def font(size, bold=False):
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    names = [
        windows / ("msyhbd.ttc" if bold else "msyh.ttc"),
        ROOT / "fonts" / "NotoSansCJKsc-Regular.otf",
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    ]
    for name in names:
        if name.is_file():
            return ImageFont.truetype(str(name), size)
    raise ValueError("生成示例需要微软雅黑或 Noto Sans CJK SC 字体。")


def ease(value):
    return 1 - (1 - min(1, max(0, value))) ** 3


def draw_chart(draw, box, phase, progress, vertical):
    left, top, right, bottom = box
    width, height = right - left, bottom - top
    chart_top = top + round(height * .16)
    chart_base = bottom - round(height * .16)
    bar_width = round(width * .153)
    text_size = 24 if vertical else 30

    for level in (0, 6, 12, 18, 24):
        y = chart_base - round((chart_base - chart_top) * level / 24)
        draw.line((left, y, right, y), fill=RULE, width=1)

    for index, value in enumerate(VALUES):
        center = left + round(width * (.18 + .32 * index))
        scale = ease(progress * 4 - .33 * index)
        bar_top = chart_base - round((chart_base - chart_top) * value / 24 * scale)
        if bar_top < chart_base:
            draw.rounded_rectangle((center-bar_width//2, bar_top, center+bar_width//2, chart_base),
                                   radius=4, fill=BLUE if index != 1 or phase == 0 else "#4764f3")
        if scale > .55:
            draw.text((center, bar_top-6), str(value), font=font(text_size, True), fill=INK, anchor="mb")
        draw.text((center, chart_base+12), f"第 {index+1} 次", font=font(15), fill=MUTED, anchor="mt")

    if phase == 3 and progress > .18:
        y = chart_base - round((chart_base-chart_top) * .75)
        end = left + round(width * ease((progress-.18)*4))
        draw.line((left, y, end, y), fill=YELLOW, width=5)
        if progress > .5:
            marker = "平均线"
            marker_width = round(draw.textlength(marker, font=font(14)))
            draw.rounded_rectangle((right-marker_width-14, y-12, right, y+12), radius=3, fill=YELLOW)
            draw.text((right-7, y), marker, font=font(14, True), fill=INK, anchor="rm")


def draw_equation(draw, box, phase, progress, vertical):
    left, top, right, bottom = box
    width, height = right - left, bottom - top
    center, center_y = (left+right)//2, (top+bottom)//2
    large = 51 if vertical else 74
    draw.rounded_rectangle(box, radius=8, fill=INK)
    equation = "12 + 18 + 24" if phase == 1 else "54 ÷ 3"
    result = "54 分钟" if phase == 1 else "18 分钟"
    draw.text((center, center_y-height*.18), equation, font=font(large, True), fill=PAPER, anchor="mm")
    line_end = left + width * (.12 + ease(progress * 3) * .76)
    draw.line((left+width*.12, center_y, line_end, center_y), fill="#778af7", width=2)
    if progress > .18:
        rise = round(12 * (1-ease((progress-.18)*4)))
        draw.text((center, center_y+height*.18+rise), "= " + result,
                  font=font(large, True), fill=YELLOW, anchor="mm")


def frame(phase, progress, vertical):
    width, height = (450, 800) if vertical else (960, 540)
    picture = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(picture)
    margin = 26 if vertical else 60
    header_y = 56 if vertical else 28
    title_y = 124 if vertical else 80
    draw.rectangle((margin, header_y, margin+20, header_y+20), fill=YELLOW)
    draw.line((margin+6, header_y+15, margin+10, header_y+5), fill=INK, width=2)
    draw.line((margin+11, header_y+15, margin+15, header_y+5), fill=INK, width=2)
    draw.text((margin+28, header_y+10), "CutTalk / 通勤记录", font=font(16, True), fill=MUTED, anchor="lm")
    draw.text((width-margin, header_y+10), "单位 / 分钟", font=font(15), fill=MUTED, anchor="rm")
    draw.line((margin, header_y+36, width-margin, header_y+36), fill=RULE, width=1)
    draw.text((margin, title_y), TITLES[phase], font=font(36 if vertical else 50, True), fill=INK, anchor="lt")
    chart_area = (margin, 234 if vertical else 174, width-margin, 644 if vertical else 460)
    if phase in (1, 2):
        draw_equation(draw, chart_area, phase, progress, vertical)
    else:
        draw_chart(draw, chart_area, phase, progress, vertical)
    draw.rectangle((0, height-4, round(width*(phase+progress)/len(TITLES)), height-1), fill=BLUE)
    return picture


def clip(path, phase, vertical):
    width, height = (450, 800) if vertical else (960, 540)
    command = [media.FF, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
               "-r", str(FPS), "-i", "pipe:0", "-an", "-c:v", "libx264", "-threads", "2", "-preset", "veryfast",
               "-crf", "19", "-pix_fmt", "yuv420p", str(path)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        try:
            for index in range(DUR * FPS):
                process.stdin.write(frame(phase, index/(DUR*FPS-1), vertical).tobytes())
        finally:
            process.stdin.close()
        if process.wait():
            raise RuntimeError("示例生成失败。")


def rows():
    return [dict(start=index*DUR, end=(index+1)*DUR, text=line) for index, line in enumerate(LINES)]


def build(destination=DEST):
    destination.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination) as temporary:
        stage = Path(temporary)
        for index in range(len(TITLES)):
            clip(stage / f"ref-{index}.mp4", index, False)
            clip(stage / f"own-{index}.mp4", index, True)
        (stage / "list.txt").write_text("".join(f"file 'ref-{index}.mp4'\n" for index in range(len(TITLES))), encoding="ascii")
        media.ff(["-y", "-loglevel", "error", "-f", "concat", "-safe", "1", "-i", "list.txt", "-c", "copy",
                  "-movflags", "+faststart", "desk-reference.mp4"], cwd=stage)
        media.srt_out(rows(), stage / "reference.srt")
        for name in ["desk-reference.mp4", "reference.srt", *(f"own-{index}.mp4" for index in range(len(TITLES)))]:
            (stage / name).replace(destination / name)


def populate():
    assets = ("source.mp4", "reference.srt", "short.mp4", "captions.srt", "provenance.json")
    if all((CLIP_DEST / name).is_file() for name in assets):
        return _populate_clip()
    return _populate_commute()


def _existing_demo(app, revision):
    for entry in app.projects():
        project = app.get(entry["id"])
        if project.get("demo_revision") == revision:
            return project
    return None


def _populate_clip():
    import app

    assets = ("source.mp4", "reference.srt", "short.mp4", "captions.srt", "provenance.json")
    if not all((CLIP_DEST / name).is_file() for name in assets):
        raise ValueError("短片示例素材不完整。")
    with app.guard:
        existing = _existing_demo(app, CLIP_REVISION)
        if existing is not None:
            return existing

        provenance = json.loads((CLIP_DEST / "provenance.json").read_text(encoding="utf-8"))
        source_file = CLIP_DEST / "source.mp4"
        source_info = media.inspect_video(source_file)
        source_rows = media.parse_srt((CLIP_DEST / "reference.srt").read_bytes(), source_info["duration"])
        project = app.fresh(CLIP_TITLE + " · 示例")
        clip = app.clip_fields({"segments": provenance["export"]["segments"], "title": CLIP_TITLE},
                               source_info["duration"])
        export_id = app.uid()
        clip.update(id=app.uid(), export=export_id,
                    reason="从图表的两端比较收入和预期寿命。原片数据整理于 2015 年。")
        # The source chart has labels but no original speech captions.
        # The export preview should not repeat the detector's false positive.
        stats = dict(provenance["export"]["stats"])
        stats["review"] = [point for point in stats["review"] if point["kind"] != "captions"]
        exported = dict(id=export_id, mode="clip", framing="fit", created=project["created"],
                        clip=0, title=CLIP_TITLE, **stats)
        project.update(demo=True, demo_revision=CLIP_REVISION, demo_credit=provenance["credit"],
                       source=app.item(source_file, source_info, "Gapminder · 收入与预期寿命.mp4"),
                       rows=source_rows, ideas=media.candidates(source_rows, source_info["duration"]),
                       idea=CLIP_TITLE, clips={"method": "示例 · 本地模型选段", "items": [clip]})
        folder = app.DATA / project["id"]
        with tempfile.TemporaryDirectory(dir=app.DATA, prefix=".demo-") as temporary:
            stage = Path(temporary) / "project"
            preview = stage / export_id
            preview.mkdir(parents=True)
            shutil.copyfile(source_file, stage / source_file.name)
            for name in ("short.mp4", "captions.srt"):
                shutil.copyfile(CLIP_DEST / name, preview / name)
            stage.rename(folder)
            try:
                app.save(project, export=exported)
            except BaseException:
                folder.rename(stage)
                raise
        return project


def _populate_commute():
    import app

    reference = DEST / "desk-reference.mp4"
    with app.guard:
        existing = _existing_demo(app, REVISION)
        if existing is not None:
            return existing
        files = ("desk-reference.mp4", "reference.srt", *(f"own-{i}.mp4" for i in range(len(TITLES))))
        if not all((DEST / name).is_file() for name in files):
            build()
        project = app.fresh(TITLE + " · 示例")
        folder = app.DATA / project["id"]
        folder.mkdir(parents=True)

        def copy(name, label=None):
            target = folder / name
            shutil.copyfile(DEST / name, target)
            return app.item(target, media.inspect_video(target), label or name)

        project.update(demo=True, demo_revision=REVISION, source=copy(reference.name, "平均值.mp4"), idea=TITLE,
                       resources="三次虚构通勤记录，单位是分钟。", rows=rows(),
                       ideas=media.candidates(rows(), DUR*len(TITLES)))
        project["shots"] = [dict(id=app.uid(), action=action, line=line, seconds=DUR, offset=0, take=copy(f"own-{index}.mp4"))
                            for index, (action, line) in enumerate(zip(DESC, LINES))]
        app.save(project)
        return project


if __name__ == "__main__":
    build()
