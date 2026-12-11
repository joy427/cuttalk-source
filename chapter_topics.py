"""Short, source-grounded headings for the playback timeline."""

from collections import Counter
import re

from clip_complete import STOP_WORDS


# A heading describes the subject shared by the cues. It does not state a result
# or supply figures that a short label cannot qualify.
THEMES = tuple((heading, tuple(re.compile(pattern) for pattern in patterns)) for heading, patterns in (
    ("长债抛售与融资成本", (r"长期(?:国债|利率)|长债", r"抛售|卖国债", r"(?:借债|借贷|融资)成本")),
    ("通胀解释的局限", (r"通胀|通货膨胀", r"长期利率|长期国债|长期收益率", r"反常|不合理|疑点|矛盾|背离")),
    ("央行与政府的困境", (r"央行", r"政府|财政", r"困境|两难|紧张|不满")),
    ("通胀与加息预期", (r"通胀|通货膨胀", r"加息", r"预期|市场预计")),
    ("多国国债收益率", (r"多国|各国|全球", r"国债", r"收益率")),
    ("长短期利率", (r"短期利率", r"长期利率")),
    ("销量与收入", (r"销量|售出", r"营业额|收入|营收")),
    ("收入与毛利", (r"收入|营业额|营收", r"毛利|毛利率")),
    ("成本与定价", (r"成本", r"定价|售价")),
    ("条件与适用范围", (r"(?:适用|只适合|不适合)", r"前提|条件|范围|例外")),
    ("称重与读数", (r"称重|秤", r"读数|重量|克")),
    ("采光与窗户", (r"采光|自然光", r"窗户|落地窗|窗边")),
))

CLAUSE = re.compile(r"[，、。．！？；：,.!?;:()（）\n]|(?:但是|不过|因为|所以说|所以|如果|因此|然后|这样一来|"
                    r"其实|就是说|今天给|你看|我们先|已经|同时|纷纷|就会|才会|反倒|至少)")
NOMINAL = re.compile(
    r"[\u3400-\u9fff]{1,9}?(?:收益率|利率|毛利率|增长率|债务陷阱|债务|成本|需求|供给|供需|风险|困境|"
    r"流程|步骤|标准|方法|机制|结果|条件|历史|案例|预算|变化|对比|空间|动线|系统|模型|功能|设置|材料|"
    r"动作|姿态|读数|误差|数据|分布|曲线|结构|设计|效率|结论|原因|温度|湿度|距离|速度|体积|重量)")
FILLERS = re.compile(r"^(?:的|了|呢|啊|这个|这些|那个|那些|就是|的是|来说|这个时候|大家|我们|你们|他们|"
                     r"会有|怎么|为什么|如何|有没有|没有|只要|只会|还是|可以|非常|关于|然后|提高|降低|计算)+")
LATIN_WORD = r"[^\W\d_]+(?:[-’'][^\W\d_]+)*"
LATIN_STOP = STOP_WORDS | set("is are was were will would should with this that why what how where "
                            "il est les une des que pour und ist der die das el la los las este como".split())
ROLE_FALLBACK = {"hook": "主题与问题", "context": "背景与前提", "end": "总结与结果",
                 "explain": "过程与依据"}
HEADING_VARIANTS = {"多国国债收益率": ("国债收益率", "国债"), "通胀与加息预期": ("加息预期", "加息"),
                    "通胀解释的局限": ("通胀反例", "通胀"), "长债抛售与融资成本": ("长债抛售", "抛售"),
                    "央行与政府的困境": ("财政困境", "财政")}


def subject_heading(texts, role):
    """Use the retained span as evidence, never a single sentence prefix."""
    texts = [text for text in texts if text.strip()]
    combined = " ".join(texts)
    for heading, patterns in THEMES:
        if all(pattern.search(combined) for pattern in patterns):
            return heading

    subjects = Counter()
    display = {}
    for text in texts:
        for clause in CLAUSE.split(text):
            clause = FILLERS.sub("", clause.strip())
            phrases = [match[0] for match in NOMINAL.finditer(clause) if 3 <= len(match[0]) <= 12]
            if not re.search(r"[\u3041-\u30ff\u3400-\u9fff]", clause):
                words = re.findall(LATIN_WORD, clause)
                for size in (2, 3):
                    for start in range(len(words) - size + 1):
                        group = words[start:start+size]
                        if all(word.casefold() not in LATIN_STOP and len(word) > 1 for word in group):
                            phrases.append(" ".join(group))
            for phrase in phrases:
                key = phrase.casefold()
                display.setdefault(key, phrase)
            subjects.update({phrase.casefold() for phrase in phrases})
    if subjects:
        ranked = sorted(subjects, key=lambda value: (-subjects[value], -min(len(value), 12), value))
        for key in ranked:
            # Isolated Latin n-grams can be fragments of incidental speech.
            if subjects[key] >= 2 or re.search(r"[\u3400-\u9fff]", key):
                return display[key]
    return ROLE_FALLBACK.get(role, "原片内容")
