"""Start, reuse, or switch the local CutTalk workbench."""

import json
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
import webbrowser

from desktop_runtime import data_directory, install_routes, listen_port, workspace_id


ROOT = Path(__file__).resolve().parent
LOOPBACK = build_opener(ProxyHandler({}))


def read_local(url):
    try:
        with LOOPBACK.open(url, timeout=0.8) as response:
            return json.load(response)
    except (OSError, ValueError):
        return None


def wait_for(check, timeout, process=None):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if check():
            return True
        if process is not None and process.poll() is not None:
            return False
        time.sleep(0.15)
    return False


def stop_runtime(url, workspace):
    request = Request(
        url + "api/runtime/stop", method="POST",
        data=json.dumps({"workspace": workspace}).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-ShotBench": "local"},
    )
    try:
        with LOOPBACK.open(request, timeout=4) as response:
            if not json.load(response).get("stopping"):
                raise ValueError("Unexpected stop response")
    except HTTPError as exc:
        if exc.code == 409:
            raise SystemExit("工作台正在处理任务。请等待任务完成，再打开另一个版本。") from None
        raise SystemExit("无法退出当前工作台。") from None
    except (OSError, ValueError):
        raise SystemExit("无法退出当前工作台。") from None
    if not wait_for(lambda: read_local(url + "api/status") is None, 15):
        raise SystemExit("工作台尚未退出，请稍后重试。")


def serve():
    import uvicorn
    import app as studio

    server = uvicorn.Server(uvicorn.Config(
        studio.app, host="127.0.0.1", port=listen_port(), access_log=False, proxy_headers=False,
        timeout_graceful_shutdown=10,
    ))
    install_routes(studio.app, studio.DATA, studio.guard, studio.busy, studio.VERSION, server)
    server.run()


@contextmanager
def startup_lock(data):
    if os.name != "nt":
        yield
        return
    import msvcrt

    data.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + 40
    with (data / "desktop-start.lock").open("a+b") as handle:
        handle.seek(0)
        while True:
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError as error:
                if time.monotonic() >= deadline:
                    raise SystemExit("短剪仍在启动。请稍候再试。") from error
                time.sleep(.15)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def ensure_runtime(url, data, workspace, version, stop):
    running = read_local(url + "api/runtime")
    if isinstance(running, dict) and running.get("product") == "cuttalk-community":
        if running.get("workspace") != workspace:
            raise SystemExit("端口上已有另一个短剪工作区，请先退出它或换用一个本机端口。")
        if stop or (version and version != running.get("version")):
            stop_runtime(url, workspace)
            running = None
    elif read_local(url + "api/status") is not None:
        raise SystemExit("端口被其他服务占用。请先退出该服务或换用一个本机端口。")

    if stop:
        return
    if running is None:
        temp = data / "temp"
        temp.mkdir(exist_ok=True, parents=True)
        env = dict(os.environ, SHOTBENCH_DATA=str(data), TEMP=str(temp), TMP=str(temp),
                   PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        log_path = data / "server.log"
        executable = Path(sys.executable)
        # Start Menu runs pythonw to hide its own console. The server still needs log streams.
        if executable.name.casefold() == "pythonw.exe":
            executable = executable.with_name("python.exe")
        with log_path.open("ab") as log:
            child = subprocess.Popen(
                [str(executable), "-B", str(ROOT / "launch.py"), "--serve"], cwd=ROOT,
                env=env, stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

        def ready():
            result = read_local(url + "api/runtime")
            return (isinstance(result, dict) and result.get("product") == "cuttalk-community"
                    and result.get("workspace") == workspace and (not version or result.get("version") == version))

        if not wait_for(ready, 25, child):
            raise SystemExit(f"工作台未能启动。请查看 {log_path}")


def main():
    if "--serve" in sys.argv:
        serve()
        return

    url = f"http://127.0.0.1:{listen_port()}/"
    data = data_directory(ROOT)
    workspace = workspace_id(data)
    version = None
    stop = "--stop" in sys.argv
    with startup_lock(data):
        ensure_runtime(url, data, workspace, version, stop)
    if not stop and "--no-browser" not in sys.argv:
        webbrowser.open(url)
    if stop:
        return
    if sys.stdout is not None:
        print(url)


if __name__ == "__main__":
    main()
