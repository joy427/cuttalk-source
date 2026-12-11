"""Optional CPU-only multilingual subtitle pack; the video and text stay on disk."""

from functools import lru_cache
import importlib.util
import os
from pathlib import Path
import re
import sys


LANGUAGES = {"zh": "中文", "en": "英语", "es": "西班牙语", "fr": "法语", "ja": "日语", "de": "德语"}
TARGETS = ("zh", "en")
MODEL_ROOT = Path(os.environ.get("SHOTBENCH_MODELS") or Path(__file__).resolve().parent / "models")
PACK = Path(os.environ.get("CUTTALK_SUBTITLE_PACK", MODEL_ROOT / "multilingual-subtitles"))


def add_runtime():
    site = PACK / "site-packages"
    if site.is_dir() and str(site) not in sys.path:
        sys.path.insert(0, str(site))


def whisper_paths():
    folder = PACK / "whisper"
    paths = [folder / name for name in ("tiny-encoder.int8.onnx", "tiny-decoder.int8.onnx", "tiny-tokens.txt")]
    return paths if all(path.is_file() for path in paths) else None


def model_path(source, target):
    return PACK / "translate" / f"{source}-{target}"


def available(source, target):
    add_runtime()
    if not all(importlib.util.find_spec(package) for package in ("ctranslate2", "sentencepiece")):
        return False
    if source not in LANGUAGES or target not in TARGETS:
        return False
    if source == target:
        return True
    if source != "en" and target == "zh":
        return available(source, "en") and available("en", "zh")
    root = model_path(source, target)
    return (root / "sentencepiece.model").is_file() and (root / "model/model.bin").is_file()


def status():
    from whisper_cpp import paths as compact_whisper_paths

    languages = [lang for lang in LANGUAGES if all(available(lang, target) for target in TARGETS)]
    return {"asr": whisper_paths() is not None or compact_whisper_paths(PACK) is not None,
            "translation": bool(languages), "translation_languages": languages}


@lru_cache(maxsize=1)
def classifier():
    add_runtime()
    try:
        from py3langid.langid import LanguageIdentifier, MODEL_FILE
        identifier = LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)
        identifier.set_languages(LANGUAGES)
        return identifier
    except (ImportError, OSError, AttributeError, ValueError):
        return None


def language(text):
    text = text.strip()
    if not text:
        return None
    if re.search(r"[\u3041-\u30ff]", text):
        return "ja"
    if re.search(r"[\u3400-\u9fff]", text):
        return "zh"
    if not re.search(r"[A-Za-zÀ-ÿ]", text):
        return None
    if identify := classifier():
        return identify.classify(text)[0]
    words = set(re.findall(r"[a-zà-ÿ]+", text.casefold()))
    clues = {"es": {"que", "pero", "una", "del", "los", "las", "usted", "hola", "gracias"},
             "fr": {"avec", "dans", "les", "une", "est", "pas", "pour", "bonjour", "merci"},
             "de": {"und", "der", "die", "ein", "dass", "nicht", "wir", "hallo", "danke"}}
    lead = max(clues, key=lambda lang: len(words & clues[lang]))
    return lead if len(words & clues[lead]) >= 2 else "en"


@lru_cache(maxsize=2)
def translator(source, target):
    if not available(source, target):
        raise ValueError(f"本机缺少{LANGUAGES[source]}转{LANGUAGES[target]}语言包。请安装短剪离线字幕组件，或导入同一原片的中英 SRT。")
    import ctranslate2
    import sentencepiece

    root = model_path(source, target)
    engine = ctranslate2.Translator(str(root / "model"), device="cpu", compute_type="int8",
                                  inter_threads=1, intra_threads=3)
    return engine, sentencepiece.SentencePieceProcessor(model_file=str(root / "sentencepiece.model"))


def translate(texts, source, target, *, partial=False):
    if source == target:
        return list(texts)
    if source != "en" and target == "zh":
        intermediate = translate(texts, source, "en", partial=partial)
        return translate(intermediate, "en", "zh", partial=partial)
    engine, tokenizer = translator(source, target)
    tokens = [tokenizer.encode(value, out_type=str) if value else [] for value in texts]
    if not partial and any(len(value) > 220 for value in tokens):
        raise ValueError("字幕句子过长，无法安全保持中英时间对齐。请把这句拆短后重新导出。")
    selected = [(i, value) for i, value in enumerate(tokens) if 0 < len(value) <= 220]
    translated = [None] * len(tokens)
    if selected:
        rows = engine.translate_batch([value for _, value in selected], beam_size=3,
                                      max_input_length=256, max_decoding_length=300)
        for (i, _), row in zip(selected, rows):
            translated[i] = " ".join(tokenizer.decode(row.hypotheses[0]).replace("▁", " ").split())
    return translated
