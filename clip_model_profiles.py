"""Local per-provider preferences and Windows-protected API credentials."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from urllib.parse import urlsplit

import clip_model_provider


def preset(provider, label, base_url, model, console_url="", *, editable=False, key_required=True, remote=True):
    return dict(id=provider, label=label, base_url=base_url, default_model=model,
                console_url=console_url, editable_url=editable, key_required=key_required, remote=remote)


PROVIDERS = (
    preset("local", "本机 Qwen", "", "Qwen3-4B-Instruct-2507", key_required=False, remote=False),
    preset("doubao", "豆包 · 火山方舟", "https://ark.cn-beijing.volces.com/api/v3",
           "doubao-seed-2-1-pro-260915", "https://ark.volcengine.com/region:cn-beijing/apikey"),
    preset("kimi", "Kimi · 月之暗面", "https://api.moonshot.cn/v1", "kimi-k3.1-pro",
           "https://platform.kimi.com/console/api-keys"),
    preset("deepseek", "DeepSeek", "https://api.deepseek.com", "deepseek-flash",
           "https://platform.deepseek.com/api_keys"),
    preset("qwen", "通义千问 · 阿里云百炼", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus",
           "https://bailian.console.aliyun.com/?apiKey=1", editable=True),
    preset("openai", "OpenAI", "https://api.openai.com/v1", "gpt-4.1-mini",
           "https://platform.openai.com/api-keys"),
    preset("ollama", "本机 Ollama", "http://127.0.0.1:11434/v1", "qwen3:4b",
           "https://ollama.com/download", editable=True, key_required=False, remote=False),
    preset("compatible", "OpenAI 兼容服务", "", "", editable=True, key_required=False, remote=False),
)
BY_ID = {item["id"]: item for item in PROVIDERS}
_LOCK = RLock()
_CHAT = "/chat/completions"


def _preset(provider):
    if not isinstance(provider, str) or provider not in BY_ID:
        raise ValueError("请选择已支持的模型服务。")
    return BY_ID[provider]


def _path(data, provider):
    return Path(data) / "clip-model-profiles" / (provider + ".vault")


def _protect(data, encrypt):
    if os.name != "nt":
        raise ValueError("本机密钥保存需要 Windows 凭据保护。")
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    command = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    command.argtypes = [ctypes.POINTER(Blob), wintypes.LPVOID, wintypes.LPVOID,
                        wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(Blob)]
    command.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel32.LocalFree.restype = wintypes.HLOCAL
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    result = Blob()
    if not command(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ValueError("Windows 凭据保护失败。")
    try:
        return ctypes.string_at(result.data, result.length)
    finally:
        kernel32.LocalFree(result.data)


def _read(data, provider):
    try:
        protected = _path(data, provider).read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        raise ValueError("无法读取本机模型配置。") from None
    try:
        profile = json.loads(_protect(protected, False))
        fields = ("base_url", "model", "api_key", "endpoint")
        if not isinstance(profile, dict) or not all(isinstance(profile.get(field), str) for field in fields):
            raise ValueError
        return profile
    except (OSError, ValueError):
        raise ValueError("无法解密此服务的本机配置。请删除保存的配置后重新填写。") from None


def _write(data, provider, profile):
    protected = _protect(json.dumps(profile, ensure_ascii=False).encode("utf-8"), True)
    path = _path(data, provider)
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, prefix=provider + ".", suffix=".tmp", delete=False) as output:
            temporary = Path(output.name)
            output.write(protected)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    except OSError:
        raise ValueError("无法将模型配置保存到本机。") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _public(profile):
    return dict(base_url=profile["base_url"], model=profile["model"], key_saved=bool(profile["api_key"]))


def describe(data):
    profiles = {
        "local": dict(base_url="", model=BY_ID["local"]["default_model"], key_saved=False),
    }
    with _LOCK:
        for provider in BY_ID:
            if provider == "local":
                continue
            try:
                stored = _read(data, provider)
            except ValueError:
                continue
            if stored is not None:
                profiles[provider] = _public(stored)
    return {"providers": [dict(item) for item in PROVIDERS], "profiles": profiles,
            "local_available": clip_model_provider.local_paths() is not None}


def _provider_endpoint(preset, config):
    provider = preset["id"]
    actual = urlsplit(config["url"])
    canonical_base = config["url"].removesuffix(_CHAT)
    if not preset["editable_url"] and canonical_base != preset["base_url"]:
        raise ValueError("此预设使用供应商官方地址。其他地址请选择兼容服务。")
    if provider == "ollama" and not config["loopback"]:
        raise ValueError("本机 Ollama 需使用回环地址。远程服务请选择兼容服务。")
    if provider == "ollama" and config["model"].casefold().endswith((":cloud", "-cloud")):
        raise ValueError("本机 Ollama 请选择已下载的模型。云模型请选择兼容服务并填写其远程地址。")
    if provider == "qwen":
        host = actual.hostname or ""
        official = host in ("dashscope.aliyuncs.com", "dashscope-intl.aliyuncs.com") or host.endswith(".maas.aliyuncs.com")
        if (not official or actual.scheme != "https" or actual.port not in (None, 443)
                or actual.path != "/compatible-mode/v1" + _CHAT):
            raise ValueError("千问预设需使用阿里云百炼的官方兼容地址。")
    return canonical_base


def _configuration(preset, raw, previous, *, require_consent):
    provider = preset["id"]
    base = raw.get("base_url", previous["base_url"] if previous else preset["base_url"])
    model = raw.get("model", previous["model"] if previous else preset["default_model"])
    key = raw.get("api_key", "")
    if isinstance(base, str) and not base.strip():
        base = previous["base_url"] if previous else preset["base_url"]
    if isinstance(model, str) and not model.strip():
        model = previous["model"] if previous else preset["default_model"]

    config = clip_model_provider.configuration(
        {"provider": "compatible", "base_url": base, "model": model,
         "api_key": key, "allow_remote": raw.get("allow_remote")},
        require_consent=require_consent,
    )
    canonical_base = _provider_endpoint(preset, config)
    if not config["key"] and previous and previous["endpoint"] == config["url"]:
        config["key"] = previous["api_key"]
    if preset["key_required"] and not config["key"]:
        raise ValueError("请填写此服务的 API 密钥。更换服务地址后需重新填写密钥。")
    return dict(config, provider=provider, base_url=canonical_base)


def save(data, provider, raw):
    chosen = _preset(provider)
    if not isinstance(raw, dict) or raw.get("provider", provider) != provider:
        raise ValueError("模型配置与当前服务不匹配。")
    if provider == "local":
        return describe(data)
    with _LOCK:
        previous = _read(data, provider)
        config = _configuration(chosen, raw, previous, require_consent=False)
        record = dict(base_url=config["base_url"], model=config["model"], api_key=config["key"], endpoint=config["url"])
        _write(data, provider, record)
        return describe(data)


def forget(data, provider):
    _preset(provider)
    with _LOCK:
        try:
            _path(data, provider).unlink(missing_ok=True)
        except OSError:
            raise ValueError("无法删除此模型服务的本机配置。") from None
        return describe(data)


def resolve(data, raw, *, probe=False):
    if not isinstance(raw, dict):
        raise ValueError("请选择模型来源。")
    provider = raw.get("provider")
    chosen = _preset(provider)
    if provider == "local":
        return clip_model_provider.configuration(raw)
    with _LOCK:
        previous = _read(data, provider) if raw.get("use_saved") is True else None
    return _configuration(chosen, raw, previous, require_consent=not probe)
