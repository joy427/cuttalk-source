"""Source caption splitting and optional local speech alignment."""
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
import re

import numpy as np
import media

ROOT = Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def aligner():
    import sherpa_onnx
    d = media.MODEL_ROOT/"sensevoice-small-int8"
    return sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(d/"model.int8.onnx"),
        tokens=str(d/"tokens.txt"),num_threads=2,language="auto",use_itn=True)


def caption_slices(text, limit=22):
    """Character spans, with preferential breaks at punctuation or between words."""
    offset = 0
    while offset < len(text):
        tail = text[offset:]
        stop = min(len(tail),limit)
        if len(tail)>limit:
            choices = list(re.finditer(r"[，。？！、；：,;:!?\s]",tail[:limit]))
            if choices and choices[-1].end()>=limit//2:
                stop = choices[-1].end()
        yield offset, offset+stop
        offset += stop


def recognition(text, samples, rate):
    if rate != 16000:
        from math import gcd
        from scipy.signal import resample_poly
        div = gcd(rate, 16000)
        samples = resample_poly(samples, 16000 // div, rate // div)
    rec = aligner()
    stream = rec.create_stream()
    stream.accept_waveform(16000, samples.astype(np.float32, copy=False))
    rec.decode_stream(stream)
    letters,times = [],[]
    for token,t in zip(stream.result.tokens,stream.result.timestamps):
        if token.startswith("<"):continue
        chars = token.replace("▁","").lower()
        letters.extend(chars)
        times.extend([t]*len(chars))
    matches = SequenceMatcher(None,text.lower(),"".join(letters),autojunk=False).get_matching_blocks()
    duration = len(samples)/rate
    anchors = {0:0.0,len(text):duration}
    for block in matches:
        for k in range(block.size):
            pos = block.a+k
            if 0<pos<len(text):
                anchors[pos] = min(duration,max(0,times[block.b+k]))
    keys = sorted(anchors)
    return np.interp(np.arange(len(text)+1),keys,[anchors[i] for i in keys])
