"""Stream yt-dlp's selected formats and download progress to the local job."""

from collections import deque
from dataclasses import dataclass
import json
from queue import Empty, Queue
import subprocess
from threading import Thread
import time


PROGRESS_ARGS = (
    "--progress", "--newline", "--progress-delta", "1", "--no-simulate", "--color", "never",
    "--print", "before_dl:CUTTALK_PLAN\t%(format_id)s\t%(filesize)s\t%(filesize_approx)s\t"
              "%(requested_formats.:.{format_id,filesize,filesize_approx})j",
    "--progress-template", "download:CUTTALK_DOWNLOAD\t%(info.format_id)s\t"
                           "%(progress.{status,downloaded_bytes,total_bytes,total_bytes_estimate})j",
    "--progress-template", "postprocess:CUTTALK_POST\t%(progress.status)s\t%(progress.postprocessor)s",
)


def _size(value):
    return value if type(value) is int and value > 0 else 0


def _plan_size(value):
    return int(value) if value.isascii() and value.isdecimal() else 0


def _payload(value, expected):
    try:
        data = json.loads(value)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, expected) else None


@dataclass
class _Stream:
    downloaded: int = 0
    total: int = 0
    estimated: bool = False


class _Progress:
    def __init__(self, report):
        self.report = report
        self.streams = {}
        self.planned = False
        self.stage = "extract"

    def _publish(self):
        self.stage = "download"
        downloaded = sum(stream.downloaded for stream in self.streams.values())
        label = f"正在下载 · 已下载 {downloaded / 1024**2:.1f} MiB"
        if self.planned and all(stream.total for stream in self.streams.values()):
            total = sum(max(stream.total, stream.downloaded) for stream in self.streams.values())
            estimate = "约 " if any(stream.estimated for stream in self.streams.values()) else ""
            self.report(f"{label} / {estimate}{total / 1024**2:.1f} MiB", current=downloaded, total=total)
        else:
            self.report(label)

    def consume(self, fields):
        marker = fields[0]
        if marker == "CUTTALK_PLAN" and len(fields) == 5:
            _, format_id, exact, estimate, selection = fields
            selected = _payload(selection, list) or []
            if any(not isinstance(item, dict) or not isinstance(item.get("format_id"), str) for item in selected):
                return False
            if not selected:
                selected = [{"format_id": format_id, "filesize": _plan_size(exact),
                             "filesize_approx": _plan_size(estimate)}]
            for item in selected:
                exact = _size(item.get("filesize"))
                estimate = _size(item.get("filesize_approx"))
                self.streams[item["format_id"]] = _Stream(total=exact or estimate, estimated=not exact and bool(estimate))
            self.planned = True
            self._publish()
            return True
        if marker == "CUTTALK_DOWNLOAD" and len(fields) == 3:
            _, format_id, raw = fields
            event = _payload(raw, dict)
            if not event:
                return False
            stream = self.streams.setdefault(format_id, _Stream())
            done = event.get("status") == "finished"
            downloaded = _size(event.get("downloaded_bytes"))
            exact = _size(event.get("total_bytes")) or (downloaded if done else 0)
            estimate = _size(event.get("total_bytes_estimate"))
            if exact or (estimate and (not stream.total or stream.estimated)):
                stream.total = exact or estimate
                stream.estimated = not exact
            received = downloaded or (exact if done else 0)
            advanced = received > 0 and received != stream.downloaded
            if received:
                stream.downloaded = received
            self._publish()
            return advanced or done
        if marker == "CUTTALK_POST" and len(fields) == 3 and fields[1] == "started":
            if fields[2] == "Merger":
                self.stage = "merge"
                self.report("正在合并视频与音频")
            return True
        return False


def run(args, env, report, *, idle_timeout=240, hard_timeout=3600):
    """Abort a stalled transfer while letting a slow, active one continue."""
    lines = Queue()
    diagnostics = deque(maxlen=40)
    progress = _Progress(report)

    def read(output):
        try:
            for line in output:
                lines.put(line.rstrip("\r\n"))
        finally:
            lines.put(None)

    started = active = time.monotonic()
    with subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
        reader = Thread(target=read, args=(child.stdout,), daemon=True)
        reader.start()
        try:
            while True:
                remaining = min(active + idle_timeout, started + hard_timeout) - time.monotonic()
                if remaining <= 0:
                    raise Empty
                line = lines.get(timeout=remaining)
                if line is None:
                    return child.wait(timeout=remaining), "\n".join(diagnostics).lower()
                if not line.startswith("CUTTALK_"):
                    diagnostics.append(line)
                    continue
                if progress.consume(line.split("\t")):
                    active = time.monotonic()
        except (Empty, subprocess.TimeoutExpired) as exc:
            if time.monotonic() - started >= hard_timeout:
                raise ValueError("YouTube 导入已达到下载时限。可重试或导入本地 MP4。") from exc
            labels = {"extract": "读取 YouTube 原片信息", "download": "下载 YouTube 视频", "merge": "合并 YouTube 视频与音频"}
            raise ValueError(f"{labels[progress.stage]}超时。可重试或导入本地 MP4。") from exc
        finally:
            if child.poll() is None:
                child.kill()
