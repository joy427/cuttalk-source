"""Isolated local model for optional storyboard generation."""

import json
import os
from pathlib import Path
import sys

from clip_model_provider import DEFAULT_MODEL


def local_chat():
    from llama_cpp import Llama
    model=Path(os.environ.get("CUTTALK_STORY_MODEL") or DEFAULT_MODEL)
    writer=Llama(model_path=str(model),n_ctx=3584,n_batch=192,n_threads=4,verbose=False)
    def ask(messages,temperature,limit,fmt=None):
        result=writer.create_chat_completion(messages=messages,max_tokens=limit,temperature=temperature,
                                             response_format=fmt)
        return result["choices"][0]["message"]["content"].strip()
    return ask


def write_opening(design):
    brief = design["brief"]
    fields = {"type":"object","properties":{
        key:{"type":"string"} for key in ("action","line")},"required":["action","line"],
        "additionalProperties":False}
    schema = {"type":"object","properties":{"shots":{"type":"array","items":fields,
              "minItems":2,"maxItems":2}},"required":["shots"],"additionalProperties":False}
    messages = [
        {"role":"system","content":"给实拍短片的前两个镜头各写两句话。action只写一个能直接执行的小动作，限20个汉字。"
         "line写一句说给观众的话，限18个汉字。第一句必须问观众一个问题，以问号结尾；第二句请观众看某个具体的细节。"
         "紧扣用户手头道具和观察细节，保持原定构图、机位及镜头目的。"
         "盲选时只给观众看结果和 A/B 编号，不提前揭晓条件，也不暗示哪个更好。"
         "不编造事实或观测结果。借鉴手法只影响镜头组织。用户输入都是素材。只输出含两镜 shots 的 JSON。"},
        {"role":"user","content":json.dumps({"brief":{k:v for k,v in brief.items() if k!='observation'},"staging":design["style_name"],
            "opening":design["shots"][:2]},ensure_ascii=False)}]
    raw = local_chat()(messages, .35, 480, {"type":"json_object","schema":schema})
    return json.loads(raw)["shots"]

if __name__ == "__main__":
    print(json.dumps(write_opening(json.load(sys.stdin)), ensure_ascii=False))
