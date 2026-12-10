"""Copy a single video segment, with independently previewed frame boundaries."""

import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading

import media


_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):([\d.]+),\s*start:\s*([^,]+)")
_STREAM = re.compile(r"^\s*Stream #0:\d+[^:\r\n]*:\s*(Video|Audio|Subtitle):\s*([\w]+)(.*)$", re.M)
_FRAME = re.compile(r"\bpts:\s*(-?\d+).*?\biskey:(\d+).*?\bchecksum:([0-9A-F]+)")
_FRAME_BASE = re.compile(r"\bconfig in time_base:\s*(\d+)/(\d+)")
_MP4_VIDEO = {"h264", "hevc", "mpeg4", "av1", "vp9"}
_MP4_AUDIO = {"aac", "mp3", "ac3", "eac3", "alac", "opus"}
_EPSILON = 0.000003
_COPY_FILTERS = (
    "-bsf:v", r"noise=drop=lt(pts*tb\,-0.000003)",
    "-bsf:a", r"noise=drop=lt((pts+duration)*tb\,-0.000003)",
)


def _subtitle_filters(codecs, duration):
    filters = []
    for index, codec in enumerate(codecs):
        packet_filter = r"noise=drop=lt((pts+duration)*tb\,-0.000003)"
        if codec in {"mov_text", "subrip", "ass", "ssa", "webvtt"}:
            stop = f"{duration:.6f}"
            # Keep cue text unchanged and shorten cues at the video boundaries.
            packet_filter = (
                rf"noise=drop=lte((pts+duration)*tb\,0)+gte(pts*tb\,{stop}),"
                rf"setts=ts=max(TS\,0):duration=min(PTS+DURATION\,{stop}/TB)-max(PTS\,0)"
            )
        filters.extend([f"-bsf:s:{index}", packet_filter])
    return filters


def _inspect(path):
    # FFmpeg reports stream properties without ffprobe or a full decode.
    result = subprocess.run(
        [media.FF, "-hide_banner", "-nostdin", "-i", str(path)],
        capture_output=True, timeout=25, creationflags=_NO_WINDOW,
    )
    log = result.stderr.decode("utf-8", "replace")
    match = _DURATION.search(log)
    if not match:
        raise ValueError("无法读取原片时长，请选择可以正常播放的视频文件。")
    duration = int(match[1]) * 3600 + int(match[2]) * 60 + float(match[3])
    streams = [(kind, codec, detail) for kind, codec, detail in _STREAM.findall(log)
               if "(attached pic)" not in detail]
    video = next(((codec, detail) for kind, codec, detail in streams if kind == "Video"), None)
    if video is None or duration <= 0:
        raise ValueError("文件里没有可裁切的视频画面。")
    dimensions = re.search(r"\b(\d{2,5})x(\d{2,5})(?:[\s,\[]|$)", video[1])
    if not dimensions:
        raise ValueError("无法读取原片的画面尺寸。")
    return {
        "duration": round(duration, 3), "start_time": match[4], "video": video[0],
        "width": int(dimensions[1]), "height": int(dimensions[2]),
        "audio": [codec for kind, codec, _ in streams if kind == "Audio"],
        "subtitles": [codec for kind, codec, _ in streams if kind == "Subtitle"],
    }


def _frames(path, *input_options, count=4):
    log = media.ff([
        "-loglevel", "info", "-xerror", "-copyts", "-start_at_zero", *input_options,
        "-i", path, "-map", "0:V:0", "-frames:v", count, "-an",
        "-vf", "showinfo", "-fps_mode", "passthrough", "-f", "null", "-",
    ], timeout=60)
    unit = _FRAME_BASE.search(log)
    if not unit:
        return []
    time_base = int(unit[1]) / int(unit[2])
    return [(int(timestamp) * time_base, flag == "1", checksum)
            for timestamp, flag, checksum in _FRAME.findall(log)]


def _starting_frame(source, start):
    def before(seek, count):
        return _frames(source, "-noaccurate_seek", "-ss", f"{seek:.6f}",
                       "-skip_frame", "nokey", count=count)

    frames = before(start, 4)
    eligible = [frame for frame in frames if frame[1] and frame[0] <= start + _EPSILON]
    if not eligible and start > 0:
        frames = before(max(0, start - 1), 240)
        eligible = [frame for frame in frames if frame[1] and frame[0] <= start + _EPSILON]
    if eligible:
        stamp, _, checksum = max(eligible, key=lambda frame: frame[0])
        return max(0, stamp), checksum
    # Some takes begin with a few audio-only ticks. A selection from zero
    # preserves those ticks and uses the actual first picture for validation.
    if start == 0 and frames and frames[0][1] and 0 <= frames[0][0] <= 0.5:
        return 0.0, frames[0][2]
    raise ValueError("找不到可独立解码的前置关键帧。请选择更靠后的起点或改用普通裁切。")


def _range_args(source, start, end):
    return ["-ss", f"{start:.6f}", "-i", source, "-t", f"{end - start:.6f}"]


def _packet_bounds(args):
    """Read compressed packet time stamps without retaining packet-length logs."""
    command = [
        media.FF, "-hide_banner", "-nostdin", "-v", "error", *map(str, args),
        "-map", "0:V:0", "-c:v", "copy", "-f", "framecrc", "-",
    ]
    # Stream the time stamp rows. HD/long-form clips need neither decoded
    # frames nor a huge in-memory listing while the plan is calculated.
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=_NO_WINDOW) as process:
        timer = threading.Timer(120, process.kill)
        timer.start()
        unit = 0.0
        first = math.inf
        end = -math.inf
        try:
            for line in process.stdout:
                if line.startswith(b"#tb 0:"):
                    leading, trailing = line.split(b":", 1)[1].split(b"/")
                    unit = int(leading) / int(trailing)
                elif line.startswith(b"0,"):
                    parts = line.split(b",", 4)
                    try:
                        pts = int(parts[2])
                        duration = int(parts[3])
                    except ValueError:
                        continue
                    first = min(first, pts)
                    end = max(end, pts + max(1, duration))
            result = process.wait()
        finally:
            timer.cancel()
    if result or not unit or not (math.isfinite(first) and math.isfinite(end)):
        raise ValueError("无法验证裁切区间内的视频包。请选择可正常播放的原片和有效的时间范围。")
    return first * unit, end * unit


def _local_file(source):
    path = Path(source).resolve()
    if not path.is_file():
        raise ValueError("无损裁切需要一个本地视频文件。")
    return path


def _plan(source, start, end):
    if (isinstance(start, bool) or isinstance(end, bool)
            or not isinstance(start, (int, float)) or not isinstance(end, (int, float))
            or not math.isfinite(start) or not math.isfinite(end) or not 0 <= start < end <= 7200):
        raise ValueError("请选择有效的裁切范围，起点必须早于终点。")
    info = _inspect(source)
    source_duration = info["duration"]
    if info["start_time"] not in {"0", "0.000000", "N/A"}:
        _, source_duration = _packet_bounds([
            "-copyts", "-start_at_zero", "-sseof", "-0.8", "-i", source,
        ])
    if end > source_duration + 0.015:
        raise ValueError("裁切终点超出了原片时长。")
    compatible_mp4 = (info["video"] in _MP4_VIDEO and set(info["audio"]) <= _MP4_AUDIO
                      and set(info["subtitles"]) <= {"mov_text"})
    extension = ".mp4" if compatible_mp4 else ".mkv"
    if extension == ".mkv" and "mov_text" in info["subtitles"]:
        raise ValueError("此原片的音视频与字幕无法一起无损封装。请选择普通裁切。")
    anchor, checksum = _starting_frame(source, start)
    args = _range_args(source, anchor, end)
    first, stop = _packet_bounds([*args, *_COPY_FILTERS[:2]])
    if first < -0.002 or stop <= first or end - anchor - stop > 0.5:
        raise ValueError("所选区间的时间戳无法可靠裁切。请调整选段或使用普通裁切。")
    plan = {
        "requested_start": round(start, 6), "requested_end": round(end, 6),
        "actual_start": round(anchor, 6), "actual_end": round(anchor + stop, 6),
        "duration": round(stop, 6), "source_duration": round(source_duration, 6),
        "extension": extension, "width": info["width"], "height": info["height"],
        "audio_tracks": len(info["audio"]), "subtitle_tracks": len(info["subtitles"]),
    }
    return plan, checksum, first, info


def plan_trim(source, start, end):
    """Preview the keyframe start and packet-accurate end on the source timeline."""
    plan, _, _, _ = _plan(_local_file(source), start, end)
    return plan


def _publish(staged, target):
    # Windows NTFS can publish the complete validated file without replacing
    # an existing destination. Fall back to an exclusive copy on other drives.
    try:
        os.link(staged, target)
        return
    except FileExistsError:
        raise ValueError("目标文件已存在，请选择新的导出位置。") from None
    except OSError:
        pass
    with target.open("xb") as output:
        try:
            with staged.open("rb") as source_file:
                shutil.copyfileobj(source_file, output, length=1024 * 1024)
            output.flush()
        except OSError:
            output.close()
            target.unlink(missing_ok=True)
            raise


def render_trim(source, destination, start, end, *, expected=None):
    """Stream-copy into a fresh destination and check the approved interval."""
    source = _local_file(source)
    target = Path(destination)
    if target.exists() or target.is_symlink():
        raise ValueError("目标文件已存在，请选择新的导出位置。")
    plan, checksum, first, before = _plan(source, start, end)
    if expected is not None and any(
        plan[key] != expected.get(key) for key in ("actual_start", "actual_end", "extension")
    ):
        raise ValueError("原片的无损裁切范围已变化，请重新预览确认。")
    if target.suffix.lower() != plan["extension"]:
        raise ValueError("导出文件扩展名必须和预览的无损封装格式一致。")

    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".lossless-") as scratch:
        staged = Path(scratch) / ("segment" + plan["extension"])
        flags = ["-movflags", "+faststart"] if plan["extension"] == ".mp4" else []
        media.ff([
            "-loglevel", "error", "-xerror",
            *_range_args(source, plan["actual_start"], end),
            "-map", "0:V:0", "-map", "0:a?", "-map", "0:s?",
            "-map_chapters", "-1", "-c", "copy", *_COPY_FILTERS,
            *_subtitle_filters(before["subtitles"], plan["duration"]), *flags, "-n", staged,
        ])
        after = _inspect(staged)
        if any(after[key] != before[key] for key in ("video", "width", "height", "audio", "subtitles")):
            raise ValueError("原片画面、音轨或字幕无法完整保留在目标容器中。")
        frames = _frames(staged, count=8)
        if not frames or frames[0][2] != checksum:
            raise ValueError("导出首帧与预览关键帧不一致。请选择普通裁切。")
        # Read the final GOP to check the rendered end. A format may offset
        # its time origin to fit decode timestamps; compare presentation spans.
        output_first, output_stop = _packet_bounds([
            "-copyts", "-start_at_zero", "-sseof", "-0.8", "-i", staged,
        ])
        # The tail seek may begin at a later keyframe. The decoder tells us
        # where the first presented frame of the output actually started.
        origin = frames[0][0]
        actual_end = plan["actual_start"] + first + output_stop - origin
        if output_stop <= output_first or abs(actual_end - plan["actual_end"]) > 0.006:
            raise ValueError("导出的结束位置和预览不一致。请选择普通裁切。")

        _publish(staged, target)

    return {**plan, "actual_end": round(actual_end, 6), "output_duration": after["duration"]}
