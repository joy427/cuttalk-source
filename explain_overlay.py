"""Local visual inserts and music for the existing portrait export."""

import math
import re
from bisect import bisect_right

import numpy as np
from PIL import Image, ImageDraw

from portrait import HEIGHT, WIDTH, cv2, font, wrap


MUSIC_PRESETS = ("none", "calm", "pulse")
LABELS = {"data": "关键数据", "flow": "流程", "timeline": "时间线", "relationship": "关系图",
          "space": "空间示意", "emotion": "情绪图卡"}
BG, PANEL, INK, MUTE, ACCENT = "#132322", "#1d3631", "#f5f5e8", "#b6cbc2", "#e7f49a"
PANEL_HEIGHT = 256
PANEL_MIN_HEIGHT = 208
PANEL_LEFT = 30
PADDING = 14
SAFE_TOP, SAFE_BOTTOM = 30, HEIGHT - 88
NEGATED_EMOTION = re.compile(
    r"(?:不|没(?:有)?|未)(?:是|太|很|怎么|真的?|十分|非常|感到|觉得|感觉|会|那么|完全|一点也|一点都|\s)*"
    r"(?:开心|喜悦|高兴|好笑|兴奋|惊讶|吃惊|意外|震惊|失望|难过|沮丧|伤心|遗憾|愤怒|生气|气愤)"
    r"|\b(?:not|no longer|never)\s+(?:very\s+|really\s+|feel\s+)*(?:happy|angry|excited|surprised|sad|upset)\b",
    re.I,
)


def schedule(cards, segments, fps):
    """Map source time to a frame-aligned output clock, including reordered clips."""
    candidates = []
    offset = 0
    for begin, end in segments:
        frames = round((end - begin) * fps)
        for card in cards:
            start = max(begin, card["start"])
            stop = min(end, card["end"])
            if stop > start:
                left = offset + min(frames, max(0, round((start - begin) * fps)))
                right = offset + min(frames, max(0, round((stop - begin) * fps)))
                candidates.append((left, right, card))
        offset += frames
    intervals = []
    cursor = 0
    for left, right, card in sorted(candidates, key=lambda item: (item[0], -item[1])):
        left = max(left, cursor)
        if right - left >= round(.4 * fps):
            intervals.append((left, right, card))
            cursor = right
    return intervals


def text_box(draw, center, text, width, *, size, minimum, lines, color=INK):
    for current in range(size, minimum - 1, -1):
        rows = wrap(text, current, width, keep_terms=True)
        if len(rows) <= lines:
            break
    if len(rows) > lines:
        rows = rows[:lines]
        last = rows[-1]
        while last and font(current, True).getlength(last + "…") > width:
            last = last[:-1]
        rows[-1] = last.rstrip() + "…"
    gap = current + 6
    for index, row in enumerate(rows):
        y = center[1] + (index - (len(rows) - 1) / 2) * gap
        draw.text((center[0], y), row, anchor="mm", font=font(current, True), fill=color)


def arrow(draw, start, end, color=ACCENT):
    draw.line((start, end), fill=color, width=3)
    theta = math.atan2(end[1] - start[1], end[0] - start[0])
    points = [end, *((end[0] - 11 * math.cos(theta + a), end[1] - 11 * math.sin(theta + a))
                     for a in (-.6, .6))]
    draw.polygon(points, fill=color)


def steps(draw, items, *, timeline=False):
    count = len(items)
    gap = 17
    width = (622 - gap * (count - 1)) / count
    centers = [49 + i * (width + gap) + width / 2 for i in range(count)]
    for index, (x, item) in enumerate(zip(centers, items)):
        if timeline:
            draw.line((x, 110, centers[min(index + 1, count - 1)], 110), fill=MUTE, width=3)
            draw.ellipse((x - 9, 101, x + 9, 119), fill=ACCENT)
            top, bottom, text_y = 131, 243, 187
        else:
            top, bottom, text_y = 96, 240, 172
            if index + 1 < count:
                arrow(draw, (x + width / 2 - 3, 166), (x + width / 2 + gap + 3, 166))
        draw.rounded_rectangle((x - width / 2, top, x + width / 2, bottom), 9, fill=PANEL)
        if not timeline:
            draw.text((x, 123), str(index + 1), anchor="mm", font=font(20, True), fill=ACCENT)
        text_box(draw, (x, text_y), item, width - 19, size=29, minimum=17, lines=3)


def relations(draw, items, *, space=False):
    if space:
        draw.rectangle((49, 96, 231, 246), outline=MUTE, width=2)
        for x in range(70, 225, 24):
            draw.line((x, 97, x, 245), fill=PANEL, width=1)
        for y in range(119, 239, 24):
            draw.line((50, y, 230, y), fill=PANEL, width=1)
        center = (139, 175)
        draw.ellipse((132, 168, 146, 182), fill=INK)
        for expression, label, point in (
            (r"左(?:侧|边|手边|方)|\bon the left\b", "左", (81, 175)),
            (r"右(?:侧|边|手边|方)|\bon the right\b", "右", (197, 175)),
            (r"正前方|前(?:侧|面|方)|\bin front of\b", "前", (139, 134)),
            (r"正后方|后(?:侧|面|方)|\bbehind\b", "后", (139, 215)),
        ):
            if re.search(expression, " ".join(items), re.I):
                arrow(draw, center, point)
                text_box(draw, (point[0], point[1] - 14), label, 28, size=18,
                         minimum=16, lines=1, color=ACCENT)
        text_box(draw, (139, 234), "相对方位 · 示意", 160, size=17, minimum=15, lines=1, color=MUTE)
        left = 247
    else:
        draw.rounded_rectangle((47, 124, 189, 207), 9, fill=PANEL)
        text_box(draw, (118, 166), "关联", 109, size=30, minimum=25, lines=1, color=ACCENT)
        left = 240
    gap = 6
    height = (151 - gap * (len(items) - 1)) / len(items)
    for i, item in enumerate(items):
        y = 95 + i * (height + gap) + height / 2
        if not space:
            arrow(draw, (189, 166), (left + 6, y), MUTE)
        draw.rounded_rectangle((left, y - height / 2, 670, y + height / 2), 8, fill=PANEL)
        text_box(draw, ((670 + left) / 2, y), item, 650 - left, size=27, minimum=15, lines=2)


def emotion(draw, items):
    x, y = 127, 169
    draw.ellipse((69, 111, 185, 227), fill=ACCENT)
    for dx in (-17, 17):
        draw.ellipse((x + dx - 5, y - 21, x + dx + 5, y - 11), fill=BG)
    words = " ".join(items)
    if NEGATED_EMOTION.search(words):
        draw.line((x - 20, y + 12, x + 20, y + 12), fill=BG, width=5)
    elif any(text in words for text in ("开心", "喜悦", "高兴", "好笑", "兴奋")):
        draw.arc((x - 24, y - 8, x + 24, y + 30), 14, 166, fill=BG, width=5)
    elif any(text in words for text in ("惊讶", "吃惊", "意外", "震惊")):
        draw.ellipse((x - 11, y - 1, x + 11, y + 25), outline=BG, width=5)
    elif any(text in words for text in ("失望", "难过", "沮丧", "伤心", "遗憾")):
        draw.arc((x - 22, y + 5, x + 22, y + 43), 198, 342, fill=BG, width=5)
    elif any(text in words for text in ("愤怒", "生气", "气愤")):
        draw.line((x - 23, y - 30, x - 8, y - 23), fill=BG, width=4)
        draw.line((x + 23, y - 30, x + 8, y - 23), fill=BG, width=4)
        draw.line((x - 18, y + 13, x + 18, y + 13), fill=BG, width=5)
    else:
        draw.line((x - 20, y + 12, x + 20, y + 12), fill=BG, width=5)
    for i, item in enumerate(items):
        text_box(draw, (431, 117 + (i + .5) * 105 / len(items)), item, 416,
                 size=30, minimum=18, lines=2)


def text_rows(draw, items, *, sequential=False):
    height = 160 / len(items)
    for i, item in enumerate(items):
        y = 91 + i * height
        draw.rounded_rectangle((49, y, 671, y + height - 3), 7, fill=PANEL)
        if sequential:
            draw.text((68, y + height/2), str(i+1), anchor="mm", font=font(19, True), fill=ACCENT)
        if height >= 49:
            size, minimum = 30, 18
        else:
            size, minimum = 19, 17
        text_box(draw, (368, y + height/2 - 1), item, 555, size=size, minimum=minimum,
                 lines=2, color=INK if sequential else ACCENT)


def panel(card):
    image = Image.new("RGB", (WIDTH, PANEL_HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    kind = card["kind"]
    draw.rounded_rectangle((31, 1, 688, PANEL_HEIGHT - 2), 12, outline=MUTE, width=2)
    draw.rounded_rectangle((42, 22, 172, 64), 7, fill=ACCENT)
    draw.text((107, 43), LABELS[kind], anchor="mm", font=font(24, True), fill=BG)
    text_box(draw, (424, 45), card["title"], 470, size=33, minimum=21, lines=2)
    items = card["items"]
    if kind in ("flow", "timeline"):
        if any(len(item) > 19 for item in items):
            text_rows(draw, items, sequential=True)
        else:
            steps(draw, items, timeline=kind == "timeline")
    elif kind in ("relationship", "space"):
        relations(draw, items, space=kind == "space")
    elif kind == "emotion":
        if len(items) < 4:
            emotion(draw, items)
        else:
            text_rows(draw, items)
    else:
        if any(len(item) > 24 for item in items):
            text_rows(draw, items)
        else:
            data_cells(draw, items)
    return np.asarray(image)[:, PANEL_LEFT:WIDTH - PANEL_LEFT, ::-1].copy()


def data_cells(draw, items):
    for i, item in enumerate(items):
        x = 49 + (i % 2) * 316 if len(items) > 1 else 49
        width = 307 if len(items) > 1 else 622
        y = 101 + (i // 2) * 75
        height = 66 if len(items) > 2 else 135
        draw.rounded_rectangle((x, y, x + width, y + height), 9, fill=PANEL)
        text_box(draw, (x + width / 2, y + height / 2), item, width - 20,
                 size=35, minimum=18, lines=2, color=ACCENT)


def black_border_content(video):
    """Recognize near-solid black strips connected to the top or bottom edge."""
    pixels = video.reshape(HEIGHT, -1)
    peak = cv2.reduce(pixels, 1, cv2.REDUCE_MAX).ravel()
    floor = cv2.reduce(pixels, 1, cv2.REDUCE_MIN).ravel()
    detail = np.flatnonzero((peak > 8) | (peak - floor > 2))
    return (int(detail[0]), int(detail[-1]) + 1) if len(detail) else (0, HEIGHT)


def available_bands(occupied):
    cursor = SAFE_TOP
    for start, stop in sorted(occupied):
        end = min(SAFE_BOTTOM, (start - PADDING) // 2 * 2)
        if end - cursor >= PANEL_MIN_HEIGHT:
            yield cursor, end
        cursor = max(cursor, (stop + PADDING + 1) // 2 * 2)
    if SAFE_BOTTOM - cursor >= PANEL_MIN_HEIGHT:
        yield cursor, SAFE_BOTTOM


class Inserts:
    def __init__(self, intervals, graphics, caption_bands, fps):
        self.entries = intervals
        self.starts = [left for left, _, _ in intervals]
        self.panels = {card["id"]: panel(card) for _, _, card in intervals}
        self.exclusions = [tuple(band for a, b, band in graphics if a * fps < stop and b * fps > start)
                           for start, stop, _ in intervals]
        self.caption_bands = caption_bands
        self.slots = {}
        self.runs = [[] for _ in intervals]
        self.fps = fps

    def draw(self, video, frame, mode, occupied):
        index = bisect_right(self.starts, frame) - 1
        if index < 0 or frame >= self.entries[index][1]:
            return video
        slot_key = (index, mode, tuple(occupied))
        native = mode == "vertical"
        if slot_key not in self.slots or native:
            picture = (black_border_content(video),) if native else tuple(occupied)
            occupied_bands = picture + self.exclusions[index] + self.caption_bands.get(mode, ())
            bands = list(available_bands(occupied_bands))
            if slot_key not in self.slots:
                if not bands:
                    if not native:
                        self.slots[slot_key] = None
                    return video
                # Prefer a full-size tile; when both edges work, use the upper one.
                start, stop = max(bands, key=lambda band: min(PANEL_HEIGHT, band[1] - band[0]))
                height = min(PANEL_HEIGHT, stop - start) // 2 * 2
                y = ((start + stop - height) // 2 + 1) // 2 * 2
                tile = self.panels[self.entries[index][2]["id"]]
                if height != PANEL_HEIGHT:
                    width = round(tile.shape[1] * height / PANEL_HEIGHT) // 4 * 4
                    tile = cv2.resize(tile, (width, height), interpolation=cv2.INTER_AREA)
                self.slots[slot_key] = (y, tile)
            if native:
                y, tile = self.slots[slot_key]
                # Recheck baked-in borders on each frame. Keep the card in its original
                # position, but hide it when source content appears in that position.
                if not any(start <= y and y + len(tile) <= stop for start, stop in bands):
                    return video
        slot = self.slots[slot_key]
        if slot is None:
            return video
        y, tile = slot
        h, w = tile.shape[:2]
        x = (WIDTH - w) // 2
        result = video.copy()
        result[y:y + h, x:x + w] = tile
        runs = self.runs[index]
        if runs and runs[-1][1] == frame:
            runs[-1][1] += 1
        else:
            runs.append([frame, frame + 1])
        return result

    def report(self):
        inserted, skipped = [], []
        for (left, right, card), runs in zip(self.entries, self.runs):
            data = {"id": card["id"], "kind": card["kind"]}
            for start, end in runs:
                inserted.append(dict(data, start=round(start / self.fps, 2), end=round(end / self.fps, 2)))
            if not runs:
                skipped.append(dict(data, start=round(left / self.fps, 2), end=round(right / self.fps, 2)))
        return {"inserted": inserted, "skipped_no_space": skipped}


class Music:
    """Generate a quiet original instrumental bed, with a smoothed dialogue duck."""

    def __init__(self, preset, rate, length):
        self.preset = preset
        self.rate = rate
        self.length = length
        self.position = 0
        self.gain = .046

    def mix(self, pcm):
        rate = self.rate
        step = rate // 25
        chords = ((48, 55, 62), (45, 52, 60), (41, 48, 57), (43, 50, 59))
        for left in range(0, len(pcm), step):
            block = pcm[left:left + step]
            t = (self.position + left + np.arange(len(block))) / rate
            position = float(t[0])
            dry = block.astype(np.float32) / 32768
            speech = float(np.sqrt(np.mean(dry * dry)))
            target = .046 - .035 * min(1, speech / .045)
            next_gain = self.gain + (target - self.gain) * (.38 if target < self.gain else .09)
            gain = np.linspace(self.gain, next_gain, len(block), endpoint=False)
            self.gain = next_gain
            bar = int(position // 3.2)
            chord = chords[bar % len(chords)]
            previous = chords[(bar - 1) % len(chords)]
            phase = 2 * np.pi * t
            ramp = np.clip((t - bar * 3.2) / .32, 0, 1)
            tones = lambda notes: sum(np.sin(phase * (440 * 2 ** ((note - 69) / 12))) for note in notes)
            bed = (ramp * tones(chord) + (1 - ramp) * tones(previous)) / len(chord)
            if self.preset == "pulse":
                beat = t % .4
                bed = .72 * bed + .21 * np.sin(phase * 91) * np.exp(-beat * 33) * np.minimum(beat / .018, 1)
            fade = np.clip(np.minimum(t / .6, (self.length / rate - t) / .6), 0, 1)
            added = bed * gain * fade
            headroom = 1 - np.abs(added)
            pcm[left:left + len(block)] = np.rint((dry * headroom[:, None] + added[:, None]) * 32767).astype("<i2")
        self.position += len(pcm)
        return pcm
