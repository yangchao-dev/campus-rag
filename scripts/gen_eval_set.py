# -*- coding: utf-8 -*-
"""在百篇级语料上自动构建评测集。

思路：从语料真实条款**反向生成**题目，保证 gold 标注天然正确。
  1. 解析每篇文档，得到 (章, 条号, 条文正文) 三元组。
  2. 按条文特征分类为若干「提问模板」：时长/数值、条件、程序、禁令、机构职责等。
  3. 用模板把条文改写成自然问句（原词层），保证问句与原文有词汇重叠但不照抄。
  4. 对其中一部分再生成口语化同义改写（改写层），刻意避免出现原文关键词。
  5. 抽取语料之外的越界问题（out_of_scope），用于拒答标定。

产出：
  data/eval_set.jsonl            原词层（含 out_of_scope）
  data/eval_set.paraphrase.jsonl 改写层
随后由 build_eval_gold.py 注入 gold_text。

用法：
    python scripts/gen_eval_set.py --n-raw 150 --n-para 60 --n-oos 10
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.rag.loaders.document_loader import load_document  # noqa: E402

SEED_DOCS = ["本科生学籍管理规定", "本科生奖学金评定办法", "学生违纪处分规定", "学生宿舍管理规定"]


# --------------------------------------------------------------------------
# 条款抽取
# --------------------------------------------------------------------------

def extract_articles() -> list[dict]:
    """返回 [{doc, chapter, article, body}]。"""
    out: list[dict] = []
    for fp in sorted((ROOT / "data" / "samples").glob("*.md")):
        doc = load_document(fp)
        chapter = ""
        cur_no: str | None = None
        buf: list[str] = []

        def flush() -> None:
            if cur_no is not None and buf:
                body = "\n".join(buf).strip()
                body = re.sub(rf"^{re.escape(cur_no)}\s*", "", body).strip()
                if len(body) >= 18:
                    out.append({
                        "doc": doc.title,
                        "chapter": chapter,
                        "article": cur_no,
                        "body": body,
                    })

        for p in doc.paragraphs:
            if p.is_heading and p.heading_level == 1:
                flush()
                cur_no, buf = None, []
                chapter = p.heading_label
            elif p.is_heading and p.heading_level == 3:
                flush()
                cur_no, buf = p.heading_label, [p.text]
            elif cur_no is not None:
                buf.append(p.text)
        flush()
    return out


# --------------------------------------------------------------------------
# 提问模板：识别条文特征 -> 生成问题
# --------------------------------------------------------------------------

NUM_INTENT = [
    (r"(\d+|[一二三四五六七八九十百]+)(?:个)?工作日", "办理时限", "审核/答复"),
    (r"(\d+|[一二三四五六七八九十百]+)天", "天数", "天数"),
    (r"(\d+|[一二三四五六七八九十百]+)(?:个)?月", "月数", "月数"),
    (r"(?:一|两|三|四|五|六|七|八|九|十|\d+)年", "年限", "年限"),
    (r"不少于(\d+|[一二三四五六七八九十]+)人", "人数", "人数"),
    (r"(?:十|二?十[一二三四五六七八九]?|\d+)册", "借阅册数", "册数"),
    (r"(?:零点\d+元|\d+元)", "金额", "金额"),
    (r"百?分之[一二三四五六七八九十\d]+", "比例", "比例"),
]


def _pick_number(text: str) -> tuple[str, str] | None:
    for pat, tag, _ in NUM_INTENT:
        m = re.search(pat, text)
        if m:
            return tag, m.group(0)
    return None


def gen_question(art: dict, rng: random.Random) -> dict | None:
    """把一条条文改写成自然问句。

    关键约束：问句必须**锚定条文自身的语义**，不能只提文档主题。
    否则同一道题会对应文中多条条款，gold 标注就有歧义，评测结果失去意义。
    """
    body = art["body"]
    topic = re.sub(r"(办法|规定|细则|规范|标准|指南|制度)$", "",
                   re.sub(r"^XX大学", "", art["doc"]))
    # 统一走 _anchor：它保证锚点是完整短语，不会切断词语
    head = _anchor(art)
    if head is None:
        return None

    cands: list[str] = []

    # 1) 禁令型：紧扣被禁止的行为
    m = re.search(r"(?:严禁|不得|禁止|不准)([^，。；：\n]{3,18})", body)
    if m:
        cands.append(f"我可以{m.group(1)}吗？学校是怎么规定的？")

    # 2) 数值型：紧扣具体时限/数量/金额
    num = _pick_number(body)
    if num:
        m2 = re.search(rf"[^，。；：\n]{{0,14}}{re.escape(num[1])}[^，。；：\n]{{0,10}}", body)
        anchor = m2.group(0).strip("，。；：") if m2 else head
        cands.append(f"{topic}里「{anchor}」是怎么规定的？")

    # 3) 职责型
    m = re.search(r"([\u4e00-\u9fa5]{2,12}(?:处|中心|学院|馆|委员会|办公室|小组))负责", body)
    if m:
        cands.append(f"{topic}这件事由哪个部门负责？")

    # 4) 条件/程序型
    if any(k in body for k in ("申请", "办理", "提交", "审批")):
        cands.append(f"关于「{head}」，需要办什么手续？")

    # 5) 通用锚定式（最稳，主体）
    cands.append(f"{topic}中规定「{head}」，这具体是什么意思？")

    q = rng.choice(cands)
    if len(q) < 12:
        return None

    return {
        "question": q,
        "gold_doc": art["doc"],
        "gold_sections": [f"{art['chapter']} > {art['article']}"],
        "type": "fact",
    }


# --------------------------------------------------------------------------
# 改写层：口语化，刻意规避原文关键词
# --------------------------------------------------------------------------

# 改写层：保留条文语义锚点，但换成口语表达（模拟学生真实提问方式）
PARA_TEMPLATES = [
    ("{anchor}这事儿，学校那边到底咋说的？", "口语化：把书面表述换成日常说法"),
    ("我想问下{anchor}，学校是怎么管的？", "口语化：礼貌求助式"),
    ("{anchor}的话，具体有啥说法不？", "口语化：疑问句尾"),
    ("学校对{anchor}这块管得严不严？", "口语化：程度询问式"),
    ("关于{anchor}，有没有啥硬性要求？", "口语化：要求询问式"),
    ("{anchor}这个，我需要提前准备啥吗？", "口语化：需求式提问"),
    ("要是碰上{anchor}的情况，一般怎么处理？", "口语化：情境式提问"),
    ("{anchor}到底能不能做啊？", "口语化：可否询问式"),
]


# 无信息量的公文套话：以这些短语为锚点生成的问题没有区分度
BOILERPLATE = (
    "本校全日制普通本科", "全日制普通本科", "本规定适用于", "本办法适用于",
    "本办法所称", "本规定所称", "本校师生", "在籍学生", "本校学生",
    "自发布之日起施行", "自公布之日起施行",
)

# 机构/角色名单独出现时无法构成有效提问锚点（如「图书馆办公室」）
ORG_ONLY = re.compile(
    r"^[\u4e00-\u9fa5]{0,10}(处|中心|学院|馆|委员会|办公室|小组|秘书|辅导员|教师|人员|"
    r"管理员|责任人|代表|长|主任|处长|院长)$"
)


def _is_boilerplate(s: str) -> bool:
    return any(b in s for b in BOILERPLATE)


def _is_org_only(s: str) -> bool:
    """纯机构名/角色名：没有谓语，无法作为提问锚点。"""
    return bool(ORG_ONLY.match(s))


def _anchor(art: dict) -> str | None:
    """抽取可作锚点的**完整短语**（去掉条号与公文套话）。

    策略：取第一个完整小句，按语义边界（的 / 相关 / 应当 / 实行 …）截断，
    并清理末尾残留虚词。绝不硬切字符——早期版本 seg[:16] 会切出
    「实验室安」「相关记录保」这类断词，问题语句不通，评测结果失去意义。
    """
    body = re.sub(r"^第[一二三四五六七八九十百零〇\d]+条\s*", "", art["body"])
    seg = re.split(r"[，。；：\n]", body)[0].strip()
    seg = re.sub(r"^(学生应当|学生不得|学生可以|学校应当|学校不得|"
                 r"本办法所称|本规定所称|本办法适用于|本规定适用于|本办法|本规定)", "", seg)
    seg = seg.strip()

    def _clean(s: str) -> str:
        """清掉结尾的虚词，保证以实词收尾。

        注意只剥离**一层**：早期版本用 while 循环反复剥离，
        会把「图书馆办公室应当公开文献荐购」一路削成「图书馆办公室」，
        只剩主语而无谓语，锚点失去意义。
        """
        s = s.strip().rstrip("，、：；")
        return re.sub(
            r"(的|地|得|和|与|及|或|对|为|在|把|将|按|照|向|从|"
            r"相关|有关|以及|并且|应当|可以|负责|实行|办理|进行)$", "", s).strip()

    def _cut(s: str) -> bool:
        """判断是否切在词中间（结尾是动词/虚词的单字残片）。"""
        return bool(re.search(r"[负应实办进按对为在把将向从和与及或的]$", s))

    def ok(s: str) -> bool:
        return (5 <= len(s) <= 18 and not _is_boilerplate(s)
                and not _cut(s) and not _is_org_only(s))

    # 小句本身就在合法长度内——它天然是完整句子，直接采用，不存在断词风险
    if len(seg) <= 18:
        seg = _clean(seg)
        return seg if ok(seg) else None

    # 过长：在语义边界后断开，取最长的合法候选
    best = None
    for sep in ("相关材料", "相关记录", "的相关", "的办理", "的监督", "的评审",
                "应当", "实行", "进入", "办理", "申请", "手续", "记录", "台账", "评审", "公示"):
        idx = seg.find(sep)
        if idx < 4:
            continue
        cand = _clean(seg[: idx + len(sep)])
        if ok(cand) and (best is None or len(cand) > len(best)):
            best = cand
    if best:
        return best

    # 无法安全截断时放弃该条，宁可少几道题也不生成语句不通的题目
    return None


def gen_paraphrase(art: dict, rng: random.Random) -> dict | None:
    """生成改写层题目。

    改写层的目的：检验检索器能否在**不使用原文词汇**的情况下仍召回正确条款，
    因此这里刻意避免出现原文的完整措辞，只保留一个简短语义锚点，
    其余部分换成口语表达。
    """
    a = _anchor(art)
    if a is None:
        return None
    # 若锚点过长视为接近照抄，跳过
    if len(a) > 18:
        return None
    tpl, note = rng.choice(PARA_TEMPLATES)
    return {
        "question": tpl.format(anchor=a),
        "gold_doc": art["doc"],
        "gold_sections": [f"{art['chapter']} > {art['article']}"],
        "type": "paraphrase",
        "note": note,
    }


# --------------------------------------------------------------------------
# 越界问题（语料之外，应触发拒答）
# --------------------------------------------------------------------------

OOS = [
    "学校食堂的营业时间是几点？",
    "校车的运行路线和发车时间是什么？",
    "研究生国家助学金的发放标准是多少？",
    "学校游泳馆的门票多少钱？",
    "学校附近有哪些好吃的餐厅？",
    "今年的校运动会什么时候举办？",
    "学校快递驿站几点关门？",
    "学校停车场的收费标准是什么？",
    "学校有多少个学生社团？",
    "校长办公室的电话是多少？",
    "学校今年的录取分数线是多少？",
    "学校哪一年建校的？",
    "学校有几个校区，分别在什么位置？",
    "学校教务处的邮箱地址是什么？",
    "学校冬季供暖从什么时候开始？",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-raw", type=int, default=150, help="原词层题目数（不含越界题）")
    ap.add_argument("--n-para", type=int, default=60, help="改写层题目数")
    ap.add_argument("--n-oos", type=int, default=10, help="越界题数")
    ap.add_argument("--seed", type=int, default=20261001)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    articles = extract_articles()
    print(f"从语料中抽取出 {len(articles)} 条可用条文")
    by_doc: dict[str, list[dict]] = {}
    for a in articles:
        by_doc.setdefault(a["doc"], []).append(a)
    print(f"覆盖 {len(by_doc)} 篇文档")

    # ---- 原词层：跨文档轮流取样，保证领域均衡 ----
    docs = sorted(by_doc)
    for d in docs:
        rng.shuffle(by_doc[d])
    raw: list[dict] = []
    seen_q: set[str] = set()
    cursor = {d: 0 for d in docs}
    while len(raw) < args.n_raw:
        progressed = False
        for d in docs:
            if len(raw) >= args.n_raw:
                break
            lst = by_doc[d]
            while cursor[d] < len(lst):
                art = lst[cursor[d]]
                cursor[d] += 1
                q = gen_question(art, rng)
                if q and q["question"] not in seen_q:
                    seen_q.add(q["question"])
                    raw.append(q)
                    progressed = True
                    break
        if not progressed:
            break

    # ---- 越界题 ----
    oos_pool = [q for q in OOS if q not in seen_q]
    rng.shuffle(oos_pool)
    oos = [{"question": q, "gold_doc": "", "gold_sections": [], "type": "out_of_scope"}
           for q in oos_pool[: args.n_oos]]

    # ---- 改写层：从原词层同条文派生，但题目文本完全不同 ----
    para: list[dict] = []
    para_seen: set[str] = set()
    src_arts = articles[:]
    rng.shuffle(src_arts)
    for art in src_arts:
        if len(para) >= args.n_para:
            break
        p = gen_paraphrase(art, rng)
        if p and p["question"] not in para_seen and p["question"] not in seen_q:
            para_seen.add(p["question"])
            para.append(p)

    # ---- 写盘：保留原有 4 篇的种子题目（人工题目质量更高）----
    def load_seed(name: str) -> list[dict]:
        fp = ROOT / "data" / name
        if not fp.exists():
            return []
        rows = []
        for line in fp.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                r.pop("gold_text", None)
                rows.append(r)
        return rows

    seed_raw = [r for r in load_seed("eval_set.gold.jsonl")
                if r["gold_doc"] in SEED_DOCS and r["type"] == "fact"]
    seed_oos = [r for r in load_seed("eval_set.gold.jsonl") if r["type"] == "out_of_scope"]
    seed_para = load_seed("eval_set.paraphrase.gold.jsonl")

    seed_q = {r["question"] for r in seed_raw + seed_oos + seed_para}
    raw = [r for r in raw if r["question"] not in seed_q][: max(0, args.n_raw - len(seed_raw))]
    para = [r for r in para if r["question"] not in seed_q][: max(0, args.n_para - len(seed_para))]
    oos = [r for r in oos if r["question"] not in seed_q][: max(0, args.n_oos - len(seed_oos))]

    final_raw = seed_raw + raw + seed_oos + oos
    final_para = seed_para + para

    (ROOT / "data" / "eval_set.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in final_raw) + "\n",
        encoding="utf-8")
    (ROOT / "data" / "eval_set.paraphrase.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in final_para) + "\n",
        encoding="utf-8")

    print("\n" + "=" * 64)
    print(f"原词层：{len(final_raw)} 题（人工种子 {len(seed_raw)} + 自动 {len(raw)}"
          f" + 越界 {len(seed_oos) + len(oos)}）")
    print(f"改写层：{len(final_para)} 题（人工种子 {len(seed_para)} + 自动 {len(para)}）")
    covered = len({r["gold_doc"] for r in final_raw if r["gold_doc"]})
    print(f"原词层覆盖文档数：{covered} / {len(by_doc)}")
    print("=" * 64)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
