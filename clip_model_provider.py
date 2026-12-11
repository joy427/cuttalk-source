"""Model connections for transcript-only clip selection."""

from contextlib import contextmanager
from importlib.util import find_spec
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread
from time import perf_counter
from urllib.parse import urlsplit

import requests


ROOT = Path(__file__).resolve().parent
SCRIPT = Path(__file__).resolve()
DEFAULT_MODEL = ROOT / "models" / "writer" / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def local_paths(default_model=DEFAULT_MODEL):
    configured_python = os.environ.get("CUTTALK_STORY_PYTHON")
    python = Path(configured_python or sys.executable)
    model = Path(os.environ.get("CUTTALK_STORY_MODEL") or default_model)
    if not python.is_file() or not model.is_file():
        return None
    if not configured_python and find_spec("llama_cpp") is None:
        return None
    return python, model


def configuration(raw, *, require_consent=True):
    if not isinstance(raw, dict):
        raise ValueError("请选择模型来源。")
    if raw.get("provider") == "local":
        paths = local_paths()
        if paths is None:
            raise ValueError("本机模型尚未配置。可以选择兼容服务。")
        return {"paths": paths}
    if raw.get("provider") != "compatible":
        raise ValueError("请选择本机模型或兼容服务。")

    base, model, key = (raw.get(k, "") for k in ("base_url", "model", "api_key"))
    if not all(isinstance(v, str) for v in (base, model, key)):
        raise ValueError("请检查服务地址、模型名称和 API 密钥。")
    base, model, key = (v.strip() for v in (base, model, key))
    if not base or not model or len(base) > 512 or len(model) > 160 or len(key) > 4096:
        raise ValueError("请填写服务地址和模型名称，并检查 API 密钥。")
    if any(ord(c) <= 32 for c in base) or "\\" in base or any(not 33 <= ord(c) <= 126 for c in key):
        raise ValueError("服务地址或 API 密钥包含无效字符。")
    try:
        url = urlsplit(base)
        _ = url.port  # Raises for an invalid port.
    except ValueError:
        raise ValueError("服务地址格式无效。") from None
    local = url.hostname in LOOPBACK
    if (not url.hostname or url.username is not None or url.password is not None
            or url.query or url.fragment or not (url.scheme == "https" or (local and url.scheme == "http"))):
        raise ValueError("服务地址须为 HTTPS，或本机的 HTTP 地址。请去掉查询参数和 URL 内的凭据。")
    if require_consent and not local and raw.get("allow_remote") is not True:
        raise ValueError("请确认允许向该服务发送带时间标记的转录。")
    endpoint = base.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint += "/chat/completions"
    return {"url": endpoint, "model": model, "key": key, "loopback": local}


def _read_json(text):
    if isinstance(text, list):
        text = "".join(part.get("text", "") for part in text
                       if isinstance(part, dict) and isinstance(part.get("text"), str))
    if not isinstance(text, str):
        raise ValueError("模型返回了无法识别的内容。")
    text = text.strip()
    if text.startswith("```") and text.endswith("```") and "\n" in text:
        text = text.split("\n", 1)[1][:-3].strip()
    try:
        result = json.loads(text)
    except ValueError:
        raise ValueError("模型未返回有效的选段 JSON。") from None
    if not isinstance(result, dict):
        raise ValueError("模型未返回约定的选段对象。")
    return result


def _remote_call(session, config, messages, schema, max_tokens):
    provider = config.get("provider", "compatible")
    model = config["model"]
    instruction = {"role": "system", "content": "请只输出约定结构的有效 JSON 对象。"}
    if messages and messages[0]["role"] == "system":
        instruction["content"] = messages[0]["content"] + "\n" + instruction["content"]
        messages = messages[1:]
    body = {"model": model, "messages": [instruction, *messages], "stream": False}
    if provider == "kimi" and model.startswith("kimi-k3"):
        body["reasoning_effort"] = "low"
        max_tokens = max(max_tokens, 2048 if config.get("probe") else 4096)
    body["max_completion_tokens" if provider == "openai" else "max_tokens"] = max_tokens
    if provider in ("deepseek", "doubao") or (provider == "kimi" and model.startswith(("kimi-k2.5", "kimi-k2.6"))):
        body["thinking"] = {"type": "disabled"}
    if provider == "qwen" and model == "qwen-plus":
        body["enable_thinking"] = False
    if provider in ("compatible", "ollama"):
        body["temperature"] = 0.1
    schema_format = {"type": "json_schema", "json_schema": {"name": "cuttalk_clips", "schema": schema}}
    object_format = {"type": "json_object"}
    formats = (object_format, None) if provider == "deepseek" else (schema_format, object_format, None)
    timeout = (5, 45 if provider == "kimi" else 25) if config.get("probe") else (8, 100)
    try:
        for form in formats:
            payload = dict(body, response_format=form) if form is not None else body
            response = session.post(config["url"], json=payload, timeout=timeout, allow_redirects=False)
            if form is not None and response.status_code in (400, 422):
                detail = response.text[:2000].casefold()
                if any(word in detail for word in ("response_format", "response format", "json_schema", "json_object", "structured output")):
                    continue
            break
        if response.status_code in (401, 403):
            raise ValueError("模型服务拒绝访问，请检查 API 密钥和模型权限。")
        if response.status_code == 402:
            if provider == "deepseek":
                raise ValueError("DeepSeek API 账户余额不足（HTTP 402）。请到 DeepSeek 开放平台检查此密钥所属账号的余额，再重新测试。")
            raise ValueError("模型服务要求付费（HTTP 402）。请在服务商平台检查此账号的余额和计费状态。")
        if response.status_code == 429:
            raise ValueError("模型服务已限流或额度不足，请稍后重试。")
        if response.status_code != 200:
            raise ValueError(f"模型服务返回 HTTP {response.status_code}，请检查服务地址和模型名称。")
        try:
            choice = response.json()["choices"][0]
            content = choice["message"]["content"]
        except (ValueError, KeyError, TypeError, IndexError):
            raise ValueError("服务未返回兼容的聊天结果，请检查模型服务地址。") from None
        return _read_json(content)
    except requests.Timeout:
        raise ValueError("模型服务响应超时，请重试或选择规则选段。") from None
    except requests.RequestException:
        raise ValueError("无法连接模型服务，请检查地址和网络。") from None


def probe(config):
    """Exercise the same completion path using a fixed prompt without project data."""
    start = perf_counter()
    messages = [
        {"role": "system", "content": "This is a synthetic connection test. Return only valid JSON."},
        {"role": "user", "content": 'Return exactly this JSON object: {"ok": true}'},
    ]
    schema = {
        "type": "object", "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"], "additionalProperties": False,
    }
    with open_model(dict(config, probe=True)) as ask:
        result = ask(messages, schema, 256)
    if result.get("ok") is not True:
        raise ValueError("模型已连接，但没有按要求返回测试 JSON。请检查模型或更换模型名称。")
    return {"ok": True, "message": "模型连接成功，并返回有效 JSON。", "elapsed_ms": round(1000 * (perf_counter() - start))}


@contextmanager
def open_model(config):
    if "paths" not in config:
        with requests.Session() as session:
            session.trust_env = not config["loopback"]
            if config["key"]:
                session.headers["Authorization"] = "Bearer " + config["key"]
            yield lambda messages, schema, max_tokens: _remote_call(session, config, messages, schema, max_tokens)
        return

    python, model = config["paths"]
    results = Queue()
    try:
        process = subprocess.Popen(
            [str(python), "-B", "-X", "utf8", "-u", str(SCRIPT), str(model)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        raise ValueError("启动本机模型失败，请检查本机模型配置。") from None

    def read_replies():
        try:
            for line in process.stdout:
                results.put(line)
        finally:
            results.put(None)

    reader = Thread(target=read_replies, daemon=True)
    reader.start()

    def receive(timeout):
        try:
            line = results.get(timeout=timeout)
        except Empty:
            raise ValueError("本机模型响应超时，请缩短素材或选择规则选段。") from None
        if line is None:
            raise ValueError("本机模型已退出，请检查模型文件和可用内存。")
        return _read_json(line)

    def ask(messages, schema, max_tokens):
        try:
            process.stdin.write(json.dumps([messages, schema, max_tokens], ensure_ascii=False) + "\n")
            process.stdin.flush()
        except OSError:
            raise ValueError("本机模型已停止，请重新生成。") from None
        reply = receive(180)
        if "content" not in reply:
            raise ValueError("本机模型无法完成本次选段，请重试或选择规则选段。")
        return _read_json(reply["content"])

    try:
        if not receive(90).get("ready"):
            raise ValueError("本机模型加载失败，请检查模型文件和运行环境。")
        yield ask
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        reader.join(timeout=2)
        process.stdout.close()


def _local_worker(model):
    from llama_cpp import Llama

    llm = Llama(model_path=model, n_ctx=6144, n_batch=192, n_threads=4, verbose=False)
    print('{"ready":true}', flush=True)
    for line in sys.stdin:
        try:
            messages, schema, limit = json.loads(line)
            reply = llm.create_chat_completion(messages=messages, max_tokens=limit, temperature=.1,
                                               response_format={"type":"json_object", "schema":schema})
            print(json.dumps({"content":reply["choices"][0]["message"]["content"]}), flush=True)
        except Exception:
            print('{"error":true}', flush=True)


if __name__ == "__main__":
    _local_worker(sys.argv[1])
