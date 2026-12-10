"""Loopback runtime coordination between side-by-side Windows installations."""

import hashlib
import os
from pathlib import Path


def data_directory(root):
    local = os.environ.get("LOCALAPPDATA")
    default = Path(local) / "CutTalk" / "Community" / "Workspace" if local else root / "data"
    return Path(os.environ.get("SHOTBENCH_DATA") or default).resolve()


def listen_port():
    port = int(os.environ.get("SHOTBENCH_PORT", "8896"))
    if not 1024 <= port <= 65535:
        raise ValueError("工作台端口必须在 1024–65535 之间。")
    return port


def workspace_id(data):
    path = os.path.normcase(str(Path(data).resolve()))
    return hashlib.sha256(os.fsencode(path)).hexdigest()


def install_routes(app, data, guard, busy, version, server):
    from fastapi import HTTPException, Request
    from fastapi.responses import JSONResponse

    stop_path = "/api/runtime/stop"
    workspace = workspace_id(data)
    writes = 0

    @app.middleware("http")
    async def protect_switch(request, call_next):
        nonlocal writes
        if request.method in ("GET", "HEAD", "OPTIONS") or request.url.path == stop_path:
            return await call_next(request)
        with guard:
            if server.should_exit:
                return JSONResponse({"detail": "正在切换工作台版本。"}, status_code=503)
            writes += 1
        try:
            return await call_next(request)
        finally:
            with guard:
                writes -= 1

    @app.get("/api/runtime")
    def running_version():
        return {"product": "cuttalk-community", "workspace": workspace, "version": version}

    @app.post(stop_path)
    def stop_runtime(payload: dict, request: Request):
        if request.headers.get("x-shotbench") != "local" or payload.get("workspace") != workspace:
            raise HTTPException(403, "只能切换这个本机工作区。")
        with guard:
            if busy or writes:
                raise HTTPException(409, "短剪正在处理任务，请等待任务结束，再打开另一个版本。")
            server.should_exit = True
        return {"stopping": True}
