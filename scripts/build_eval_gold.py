"""评测集金标签构建脚本。

把 data/eval_set.jsonl 中「文档 + 章节路径」形式的标准答案，
解析成具体条款正文的**特征片段**（gold_text），写入
data/eval_set.gold.jsonl。这样评测与「切分策略」解耦：
无论哪种切分方式，只要召回的片段包含该条款，就算命中。

用法：
    python scripts/build_eval_gold.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.rag.loaders.document_loader import load_document  # noqa: E402

SRC = ROOT / "data" / "eval_set.jsonl"
DST = ROOT / "data" / "eval_set.gold.jsonl"
SNIPPET_LEN = 26  # 特征片段长度：够独特，又不至于跨块失败


def _strip_number_prefix(text: str) -> str:
    """去掉「第六条」这类条号前缀，取条文正文。"""
    return re.sub(r"^第[一二三四五六七八九十百零〇\d]+条\s*", "", text).strip()


def build_index() -> dict[str, dict[str, str]]:
    """返回 {文档标题关键词: {条号: 条文正文}}。"""
    index: dict[str, dict[str, str]] = {}
    for fp in sorted((ROOT / "data" / "samples").glob("*.md")):
        doc = load_document(fp)
        articles: dict[str, str] = {}
        current: str | None = None
        buf: list[str] = []

        for para in doc.paragraphs:
            if para.is_heading and para.heading_level == 3:
                if current is not None:
                    articles[current] = "\n".join(buf).strip()
                current = para.heading_label  # 例如「第六条」
                buf = [para.text]
            elif current is not None:
                buf.append(para.text)

        if current is not None:
            articles[current] = "\n".join(buf).strip()

        index[doc.title] = articles
    return index


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="构建带 gold_text 的评测集")
    parser.add_argument("--src", default=str(SRC.relative_to(ROOT)))
    parser.add_argument("--dst", default=str(DST.relative_to(ROOT)))
    args = parser.parse_args()

    src = ROOT / args.src
    dst = ROOT / args.dst
    if not src.exists():
        print(f"!! 找不到 {src}")
        return 1

    index = build_index()
    print("=" * 68)
    print(" 已建立条款索引")
    for title, arts in index.items():
        print(f"   {title}: {len(arts)} 条")
    print("=" * 68)

    samples = []
    for line in src.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            samples.append(json.loads(line))

    out: list[dict] = []
    matched = 0
    for s in samples:
        item = dict(s)
        gold_doc = s.get("gold_doc", "")
        if not gold_doc:
            out.append(item)  # 知识库外问题，无需 gold_text
            continue

        # 找到对应文档
        doc_title = next((t for t in index if gold_doc in t), None)
        if doc_title is None:
            print(f"  ! 未找到文档：{gold_doc}")
            out.append(item)
            continue

        # 从 gold_sections 末段取条号，如「第三章 学制与学习年限 > 第六条」-> 第六条
        sections = s.get("gold_sections") or []
        article_no = ""
        if sections:
            tail = sections[0].split(">")[-1].strip()
            m = re.match(r"^(第[一二三四五六七八九十百零〇\d]+条)", tail)
            if m:
                article_no = m.group(1)

        body = index[doc_title].get(article_no, "")
        if not body:
            print(f"  ! 未找到条款 {article_no} @ {doc_title}")
            out.append(item)
            continue

        plain = _strip_number_prefix(body).replace("\n", "")
        item["gold_text"] = plain[:SNIPPET_LEN]
        matched += 1
        out.append(item)

    dst.write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in out) + "\n",
        encoding="utf-8",
    )
    print(f"\n已写入 {dst}（{matched}/{len(out)} 条注入了 gold_text）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
