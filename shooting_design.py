"""Build an original, timed guessing/reveal storyboard from the creator's brief."""
import json
import subprocess
import sys
from pathlib import Path


STYLES = {"blind": "双画面盲选", "follow": "第一人称连续观察"}
SAMPLE = {
    "question": "哪边的光让木纹更容易看清？",
    "resources": "手机、台灯和一块有纹理的木板",
    "a": "正面照亮木板", "b": "从侧面照亮木板",
    "focus": "木结旁边的两条暗线", "observation": "", "method": "", "style": "blind", "seconds": 24,
}


def read_brief(data):
    result = {}
    for key, label, limit in (
        ("question", "观众要猜的问题", 120), ("resources", "手头的素材", 240),
        ("a", "条件 A", 60), ("b", "条件 B", 60),
        ("focus", "观察细节", 60), ("observation", "实拍观察", 160), ("method", "借鉴的拍摄手法", 160),
    ):
        value = data.get(key, "")
        if not isinstance(value, str) or len(value.strip()) > limit:
            raise ValueError(f"请检查「{label}」，最多 {limit} 字。")
        result[key] = " ".join(value.split())
        if key in ("question", "resources", "a", "b") and not result[key]:
            raise ValueError(f"请填写「{label}」。")
    if result["a"].casefold() == result["b"].casefold():
        raise ValueError("请填写两个不同的条件，让观众有机会比较。")
    style, seconds = data.get("style"), data.get("seconds")
    if style not in STYLES or type(seconds) is not int or not 10 <= seconds <= 90:
        raise ValueError("请选择拍法并填写 10–90 秒之间的整数时长。")
    method_at = data.get("method_at", 2)
    if type(method_at) is not int or not 0 <= method_at <= 3:
        raise ValueError("请选择使用参考手法的镜头。")
    return dict(result, style=style, seconds=seconds, method_at=method_at)


def make_design(brief):
    q, resources, a, b, observation = (brief[k] for k in ("question", "resources", "a", "b", "observation"))
    focus = brief["focus"] or "同一处细节"
    if brief["style"] == "blind":
        beats = [
            ("盲选", "先让观众站在一个答案上，稍后揭晓才有意义。", "上下分屏 · 同景别", "split",
             f"分别记录「{a}」和「{b}」的结果。上下各放一幅，仅标 A、B，藏起条件名称。", q, 20),
            ("找线索", "把比较范围缩小到一个看得清的细节。", "匹配特写 · 固定裁切", "detail",
             f"将上下两幅画面都裁到{focus}，保持比例一致，留一拍给观众比较。", f"只看{focus}，你选 A 还是 B？", 25),
            ("揭晓", "交代两幅画面各由什么条件产生。", "全景 · 揭示画外条件", "reveal",
             f"用{resources}展示两次拍摄的现场，把 A 标在「{a}」，B 标在「{b}」。", f"A 是{a}。B 是{b}。", 35),
            ("复看", "让观众带着条件重新检查刚才的判断。", "回到开场双画面", "compare",
             "回到相同的两幅结果画面，保留条件标签，在观察位置停住。", observation or "知道了条件，再看一遍。你还选刚才那个吗？", 20),
        ]
    else:
        beats = [
            ("预判", "先建立观众和拍摄者共享的观察位置。", "主观视角 · 中近景", "pov",
             f"把{resources}布置在取景范围，展示「{a}」的初始状态，先不展示第二次结果。", q, 20),
            ("定点", "确定参照细节，给下一步变化提供基准。", "固定近景 · 画面内指示", "mark",
             f"在「{a}」的画面内指向{focus}，让手退出并稳住机位。", f"记住{focus}。接下来盯着它看。", 20),
            ("改变", "让观众亲眼看见改变的过程。", "连续镜头 · 只动一个条件", "move",
             f"保持机位，从「{a}」切换到「{b}」，让改变的动作和观察位置同时留在画面中。", f"现在换成{b}，看刚才指过的位置。", 40),
            ("核对", "用现场细节回答开头的问题。", "同机位停留 · 局部回看", "hold",
             "在动作停止后定住镜头，指回同一处细节，给观众时间和初始状态比较。", observation or "跟你猜的一样吗？我们再看一眼刚才的位置。", 20),
        ]
    shots = []
    elapsed = weight = 0
    for role, logic, camera, layout, action, line, share in beats:
        weight += share
        end = round(brief["seconds"] * weight / 100)
        shots.append(dict(role=role, logic=logic, camera=camera, layout=layout, action=action,
                          line=line, seconds=end-elapsed))
        elapsed = end
    if brief["method"]:
        shots[brief["method_at"]]["note"] = brief["method"]
    return dict(brief=brief, style_name=STYLES[brief["style"]], shots=shots, writer="结构草案")


def polish(design):
    # Use the existing project's isolated writer process so its model memory is released.
    writer = Path(__file__).with_name("local_story_model.py")
    try:
        run = subprocess.run([sys.executable, "-X", "utf8", "-B", str(writer), "--storyboard"],
                             input=json.dumps(design, ensure_ascii=False), text=True, encoding="utf8",
                             capture_output=True, timeout=360, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if run.returncode:
            raise ValueError("本地编剧未完成，可重试或先使用结构草案。")
        revised = json.loads(run.stdout)
        if (not isinstance(revised, list) or len(revised) != 2 or
            any(not isinstance(s, dict) or any(not isinstance(s.get(k), str) or not s[k].strip()
                or len(s[k]) > limit for k, limit in (("action", 240), ("line", 85))) for s in revised)):
            raise ValueError("本地编剧的输出不完整，请重试或使用结构草案。")
    except (subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        raise ValueError("本地编剧超时或输出不完整，可重试或使用结构草案。") from exc
    used = 0
    for i, (shot, edit) in enumerate(zip(design["shots"], revised)):
        # Keep the physical setup, reveal order and timing supplied by the director.
        # The model can suggest blocking and words, but cannot replace the setup with a conflicting take.
        blocking = edit["action"].strip(' ,，"“”\n')
        if 4 <= len(blocking) <= 52:
            shot["action"] += " " + blocking
            used += 1
        line = edit["line"].strip(' ,，"“”\n')
        if (3 <= len(line) <= min(36, max(12, shot["seconds"] * 5)) and
                (i != 0 or line.endswith(("？","?")))):
            shot["line"] = line
            used += 1
    design["writer"] = "本地编剧 · 前两镜" if used else "结构草案 · 本地改写未通过篇幅或问句检查"


def fountain(design):
    brief = design["brief"]
    rows = [f"Title: {brief['question']}", "", f"# {design['style_name']}", ""]
    for index, shot in enumerate(design["shots"], 1):
        rows.extend([f".镜头 {index}　{shot['role']}", "", shot["action"], "",
                     "@旁白", shot["line"], "",
                     f"[[{shot['seconds']} 秒 / {shot['camera']} / {shot['logic']}]]", ""])
        if shot.get("note"):
            rows.extend([f"[[拍摄备注：{shot['note']}]]", ""])
    return "\n".join(rows)
