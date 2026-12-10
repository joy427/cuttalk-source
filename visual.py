"""Offline storyboard sampling, measured changes and Chinese text-to-frame retrieval."""
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import threading
import time
import numpy as np
from PIL import Image
import media
from setup_visual import ROOT as WEIGHTS, REVISION

_model = None
_model_lock = threading.Lock()
_SEARCH_VERSION = "chinese-clip-" + REVISION[:12]

class ClipEncoder:
    def __init__(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        options = ort.SessionOptions()
        options.intra_op_num_threads = 3
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        self.session = ort.InferenceSession(str(WEIGHTS / "model_quantized.onnx"), options,
                                            providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(WEIGHTS / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=52)
        cfg = json.loads((WEIGHTS / "preprocessor_config.json").read_text("utf8"))
        self.mean = np.array(cfg["image_mean"], dtype=np.float32)
        self.std = np.array(cfg["image_std"], dtype=np.float32)
        self.run_options = ort.RunOptions()
        self.run_options.only_execute_path_to_fetches = True
        self.inputs = {i.name for i in self.session.get_inputs()}

    def encode(self, text="", images=None):
        token = np.array([self.tokenizer.encode(text).ids], dtype=np.int64)
        batch = []
        for filename in images or ():
            if isinstance(filename, Image.Image):
                rgb = filename.convert("RGB")
            else:
                with Image.open(filename) as im:
                    rgb = im.convert("RGB")
            data = np.asarray(rgb.resize((224,224),Image.Resampling.BICUBIC),dtype=np.float32)/255
            batch.append(((data-self.mean)/self.std).transpose(2,0,1))
        feed = {"input_ids":token, "attention_mask":np.ones_like(token), "token_type_ids":np.zeros_like(token),
                "pixel_values":np.stack(batch) if batch else np.zeros((1,3,224,224),dtype=np.float32)}
        output = "image_embeds" if images else "text_embeds"
        vector, = self.session.run([output], {k:v for k,v in feed.items() if k in self.inputs}, self.run_options)
        return vector / np.maximum(np.linalg.norm(vector, axis=1, keepdims=True), 1e-9)

def encoder():
    global _model
    with _model_lock:
        if _model is None:
            _model = ClipEncoder()
        return _model

def windows(duration):
    if duration <= 120:
        return [(0.0, duration)]
    starts = np.linspace(0, duration-6, 12)
    return [(round(float(s),3),6.0) for s in starts]

def measure_change(previous, current):
    # Compare tiny RGB previews. The fraction describes sampled pixels, not an action label.
    delta = np.max(np.abs(current - previous), axis=2)
    return float(np.mean(delta > 24))

def collect_samples(path, duration, directory, report):
    readings = []
    spans = windows(duration)
    for k,(start, length) in enumerate(spans):
        report(f"抽取画面 · {k+1}/{len(spans)}")
        pattern = f"w{k}-"
        media.ff(["-loglevel","error","-threads","2","-ss",start,"-i",path,"-t",length,
                  "-map","0:v:0","-an","-vf","setpts=PTS-STARTPTS,fps=2:start_time=0:round=up,scale=336:240:force_original_aspect_ratio=decrease",
                  "-threads","1","-q:v","4",directory/(pattern+"%04d.jpg")])
        prev = None
        for n, image in enumerate(sorted(directory.glob(pattern+"*.jpg"))):
            t = round(start + n/2, 3)
            if t >= duration:
                break
            with Image.open(image) as im:
                pixels = np.asarray(im.convert("RGB").resize((96,64), Image.Resampling.BILINEAR), dtype=np.int16)
            change = measure_change(prev, pixels) if prev is not None else 0
            readings.append(dict(t=t, file=image, change=change, previous=len(readings)-1 if prev is not None else None))
            prev = pixels
    if not readings:
        image = directory/"first.jpg"
        media.ff(["-loglevel","error","-i",path,"-map","0:v:0","-frames:v","1","-vf",
                  "scale=336:240:force_original_aspect_ratio=decrease","-threads","1",image])
        if image.exists():readings.append(dict(t=0.0, file=image, change=0.0, previous=None))
    return readings, spans

def build(path, duration, dest, report):
    started = time.perf_counter()
    dest.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=dest) as work:
        samples, spans = collect_samples(path, duration, Path(work), report)
        if not samples:
            raise ValueError("原片没有可解码的视频帧。")
        peaks = []
        spacing = max(2, min(12, duration/8))
        for i in sorted(range(len(samples)), key=lambda i:-samples[i]["change"]):
            s = samples[i]
            if s["change"] < .015:
                break
            if all(abs(s["t"] - samples[j]["t"]) >= spacing for j in peaks):
                peaks.append(i)
            if len(peaks) == 5:break
        # Keep uniform coverage for searches even when the strongest changes cluster near the opening.
        count = min(12, max(1, int(np.ceil(duration/2))), len(samples))
        selected = set(np.rint(np.linspace(0,len(samples)-1,count)).astype(int).tolist())
        selected.update(peaks)
        selected.update(samples[i]["previous"] for i in peaks)
        frames, lookup = [], {}
        for i in sorted(selected):
            s = samples[i]
            key = str(len(frames))
            shutil.copyfile(s["file"],dest/(key+".jpg"))
            lookup[i] = key
            frames.append({"id":key,"t":s["t"]})
        events = [dict(frame=lookup[i], before=lookup[samples[i]["previous"]],t=samples[i]["t"],
                       changed=round(samples[i]["change"]*100,1)) for i in sorted(peaks)]
    sampled_s = round(time.perf_counter() - started,3)
    semantic = False
    problem = ""
    if (WEIGHTS/"model_quantized.onnx").exists():
        try:
            model = encoder()
            vectors = []
            for k in range(0,len(frames),3):
                report(f"建立本地画面索引 · {k+1}/{len(frames)}")
                filenames = [dest/(f["id"]+".jpg") for f in frames[k:k+3]]
                vectors.append(model.encode(images=filenames))
            np.save(dest/"images.npy", np.vstack(vectors),allow_pickle=False)
            semantic = True
        except Exception as e:
            problem = f"本地语义索引暂不可用（{type(e).__name__}），可查看关键帧或重新分析。"
    else:
        problem = "未找到本地视觉模型，可查看关键帧和画面变化。"
    return dict(folder=dest.name,frames=frames,events=events,sampled=len(samples),
                spans=len(spans),coverage_s=round(sum(n for _,n in spans),2),sample_s=sampled_s,
                elapsed_s=round(time.perf_counter()-started,3),semantic=semantic,problem=problem,
                model=_SEARCH_VERSION if semantic else None)

def search(info, directory, query):
    if not info or info.get("model") != _SEARCH_VERSION or not info.get("semantic"):
        raise ValueError("请先为这条原片建立画面索引。")
    matrix = np.load(directory/"images.npy", allow_pickle=False)
    vector = encoder().encode(text=query)[0]
    scores = matrix @ vector
    if len(scores) != len(info["frames"]):raise ValueError("画面索引已变更，请重新分析。")
    result = []
    for i in np.argsort(-scores, kind="stable"):
        frame = info["frames"][int(i)]
        if all(abs(frame["t"]-r["t"]) >= 1.5 for r in result):
            result.append(dict(frame, similarity=round(float(scores[i]),4)))
        if len(result) == 4:break
    return result
