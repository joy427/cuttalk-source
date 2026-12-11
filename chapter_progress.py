"""Render a timed chapter rail within the bottom safe strip of a vertical film."""

from bisect import bisect_right
import math
import re

import numpy as np
from PIL import Image, ImageDraw

from chapter_topics import HEADING_VARIANTS, subject_heading
from portrait import HEIGHT, WIDTH, font


LEFT = 48
RIGHT = WIDTH - 89
TOP = HEIGHT - 126
BOTTOM = HEIGHT - 41
BAR_Y = 55
QUIET_ONLY = re.compile(r"^(?:完整成片|新短片|待复核|原片(?:背景|证据|结果|结论|问题)|"
                       r"保留(?:原片|主题|同一|关键)|开场|收束|实拍画面)\s*$")


def label(text):
    value = " ".join(str(text or "").split()).strip("，,、。· ")
    return "" if not value or QUIET_ONLY.fullmatch(value) or value.startswith(("保留原片", "保留主题", "保留同一主题", "保留关键内容")) else value


def chapter_marks(clip, cues, fps):
    complete = clip.get("complete") or {}
    production = clip.get("production") or {}
    scope = complete.get("scope")
    beats = complete.get("beats", [])
    # Location names and marked procedure steps are section boundaries. Ordinary
    # evidence beats are quotes inside a section and do not change its heading.
    topics = (beats if scope == "route" else
              [beat for beat in beats if beat.get("purpose") == "step" or beat.get("role") == "end"]
              if scope == "procedure" else production.get("chapters", []))
    points = []
    offset = 0
    for i, segment in enumerate(clip["segments"]):
        begin, end = segment["start"], segment["end"]
        length = round((end-begin)*fps)
        section_cues = [cue for cue in cues if cue.get("segment") == i]
        if scope == "visual" and segment.get("note", "").strip():
            points.append((offset, segment["note"].strip()))
            offset += length
            continue

        windows = {offset: (None, segment.get("role"))}
        for topic in topics:
            start, stop = topic.get("start"), topic.get("end")
            if (not isinstance(start, (float, int)) or not isinstance(stop, (float, int)) or
                    not math.isfinite(start) or not math.isfinite(stop) or min(end, stop)-max(begin,start) < .2):
                continue
            frame = offset + max(0, round((start-begin)*fps))
            if frame - offset < fps:
                frame = offset
            if frame < offset + length and (frame == offset or offset + length - frame >= fps):
                heading = None if scope == "procedure" else label(topic.get("label"))
                if heading or scope == "procedure":
                    windows[frame] = (heading, topic.get("role"))

        boundaries = sorted(windows)
        for frame, stop in zip(boundaries, [*boundaries[1:], offset+length]):
            heading, role = windows[frame]
            speech = [cue["text"] for cue in section_cues if cue["start"] < stop/fps and cue["end"] > frame/fps]
            if not heading:
                heading = subject_heading(speech, role) if speech else label(segment.get("note")) or subject_heading([], role)
            if frame == offset or heading != points[-1][1]:
                points.append((frame, heading))
        offset += length
    return points, offset


def fit_text(text, face, width):
    if face.getlength(text) <= width:
        return text
    while text and face.getlength(text+"…") > width:
        text = text[:-1]
    if " " in text and re.match(r"[a-z]", text[-1:], re.I):
        tail = text.rsplit(" ", 1)[-1]
        if len(text) - len(tail) >= 7:
            text = text.rsplit(" ", 1)[0]
    return text.rstrip()+"…" if text else ""


class ChapterProgress:
    def __init__(self, clip, cues, fps):
        self.points, self.frames = chapter_marks(clip, cues, fps)
        self.starts = [at for at, _ in self.points]
        self.fps = fps
        self.size = RIGHT - LEFT
        self.track_left = 16
        self.track_right = self.size - 17
        self.track_span = self.track_right - self.track_left
        self.zones = [self.x(at) for at, _ in self.points] + [self.track_right]
        self.tiles = [self.label_tile(i) for i in range(len(self.points))]

    def x(self, index):
        return self.track_left + round(self.track_span * index / max(1, self.frames))

    def label_tile(self, active):
        base = Image.new("RGBA", (self.size, BOTTOM-TOP))
        draw = ImageDraw.Draw(base)
        draw.rounded_rectangle((0, 0, self.size-1, BOTTOM-TOP-1), 14, fill=(12, 29, 25, 219),
                               outline=(199, 228, 206, 115), width=1)
        # Put the active topic above the rail. In wide intervals show short adjacent labels.
        _, subject = self.points[active]
        term = f"{active+1:02d} / {len(self.points):02d}"
        draw.text((16, 26), term, font=font(19, True), fill="#cdeca0", anchor="lm")
        heading = font(28, True)
        draw.text((111, 25), fit_text(subject, heading, self.size-128), font=heading, fill="#ffffff", anchor="lm")
        hint = font(17, True)
        for i, (_, label_text) in enumerate(self.points):
            gap = self.zones[i+1] - self.zones[i]
            labels = (label_text, *HEADING_VARIANTS.get(label_text, ()))
            compact = next((text for text in labels if hint.getlength(text) <= gap-6), "")
            if compact:
                draw.text((self.zones[i]+1, 74), compact, font=hint,
                          fill="#edf8e3" if i == active else "#b6cdc1", anchor="lm")
        rgba = np.asarray(base, dtype=np.float32)
        alpha = rgba[:, :, 3:4] / 255
        return (rgba[:, :, :3][:, :, ::-1] * alpha, 1 - alpha)

    def draw(self, frame, index):
        active = max(0, bisect_right(self.starts, index)-1)
        color, backdrop = self.tiles[active]
        area = frame[TOP:BOTTOM, LEFT:RIGHT]
        area[:] = (area * backdrop + color).astype(np.uint8)
        prefix = self.x(min(index+1, self.frames))
        area[BAR_Y:BAR_Y+3, self.track_left:self.track_right] = (112, 125, 117)
        area[BAR_Y:BAR_Y+4, self.track_left:prefix] = (155, 238, 207)
        for at in self.zones[1:-1]:
            area[BAR_Y-5:BAR_Y+8, at:at+2] = (202, 226, 209)
        area[BAR_Y-4:BAR_Y+8, max(self.track_left,prefix-2):prefix+3] = (246, 253, 243)

    def report(self):
        return [{"start": round(frame/self.fps, 3), "end": round(stop/self.fps, 3), "label": value}
                for (frame, value), stop in zip(self.points, [*self.starts[1:], self.frames])]
