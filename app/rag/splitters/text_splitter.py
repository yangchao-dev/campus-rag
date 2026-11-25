"""文本切分器。

本模块是创新点一「面向规章类文本的语义切分策略」的核心实现。

设计对比：
  - FixedSplitter：固定长度切分（基线方案，用于对比实验）
  - SemanticSplitter：语义切分（本课题方案）

SemanticSplitter 的核心思路：**章为边界，条为基本单元**。

  1. 结构解析：由加载器给出的结构标记（第X章/节/条）划分层级；
  2. 分组：以「章」为大边界，章内以「条」为不可再分的最小语义单元；
  3. 聚合：章内相邻条文贪心合并至接近 max_size，但**绝不跨章**——
     章是主题边界，跨章合并会稀释检索语义；
  4. 语义兜底：单条即超过 max_size 时，按句子语义相似度拆分，
     并对拆出的子块补重叠；
  5. 溯源：每块记录「章 > 条」形式的 section_path（不含条文正文）。

与基线的关键差异：固定长度切分会在句子中间截断、且无法回答
「该答案出自哪一条」，语义切分则保证条款完整且可溯源。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol

from app.rag.loaders.document_loader import (
    LEVEL_ARTICLE,
    LEVEL_CHAPTER,
    LEVEL_SECTION,
    LEVEL_TITLE,
    Paragraph,
    ParsedDocument,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class Chunk:
    """切分后的文本片段。"""

    content: str
    seq_no: int
    section_path: str = ""
    """章节路径，如「第三章 学制与学习年限 > 第六条」"""

    @property
    def char_count(self) -> int:
        return len(self.content)


class Splitter(Protocol):
    """切分器接口，便于对比实验时替换实现。"""

    def split(self, doc: ParsedDocument) -> list[Chunk]: ...


# ============================================================
# 方案一：固定长度切分（基线，用于对比实验）
# ============================================================
class FixedSplitter:
    """固定长度切分：不论语义边界，每 max_size 字符切一刀。

    这是通用 RAG 流水线的默认做法，也是本课题实验一中的对照组。
    刻意不使用结构信息、不产出 section_path，以体现基线缺陷。
    """

    def __init__(self, max_size: int = 800, overlap: int = 50) -> None:
        self.max_size = max_size
        self.overlap = overlap

    def split(self, doc: ParsedDocument) -> list[Chunk]:
        text = doc.full_text
        chunks: list[Chunk] = []
        step = max(1, self.max_size - self.overlap)

        for i, start in enumerate(range(0, len(text), step)):
            piece = text[start : start + self.max_size]
            if piece.strip():
                chunks.append(Chunk(content=piece.strip(), seq_no=i))

        logger.info("[固定长度切分] {} 字 -> {} 个片段", doc.char_count, len(chunks))
        return chunks


# ============================================================
# 方案二：语义切分（本课题方案）
# ============================================================
@dataclass
class _Item:
    """章内的一个语义单元（通常是一条）。"""

    level: int
    label: str
    content: str
    section_label: str = ""
    """所属「节」的标签，无节时为空"""

    @property
    def path_tail(self) -> str:
        """本条在 section_path 中的相对路径部分。"""
        return f"{self.section_label} > {self.label}" if self.section_label else self.label


@dataclass
class _Group:
    """以「章」（或文档标题）为边界的分组。"""

    head_label: str
    head_text: str
    items: list[_Item] = field(default_factory=list)


class SemanticSplitter:
    """语义切分：章为边界，条为基本单元。"""

    def __init__(
        self,
        max_size: int = 800,
        min_size: int = 100,
        overlap: int = 50,
        sim_threshold: float = 0.65,
        embedding_fn=None,
    ) -> None:
        self.max_size = max_size
        self.min_size = min_size
        self.overlap = overlap
        self.sim_threshold = sim_threshold
        # embedding_fn 用于语义兜底环节；为 None 时退化为按长度拆分
        self.embedding_fn = embedding_fn

    # ---------- 步骤 1-2：结构解析与分组 ----------
    @staticmethod
    def _group(paragraphs: list[Paragraph]) -> list[_Group]:
        """按「章」分组，章内按「条」聚合，并逐层拼接 section_path。

        规则：
          - 文档标题 / 章  -> 开启新分组
          - 节             -> 记录为后续条文所属的节
          - 条             -> 开启新语义单元
          - 正文           -> 追加到当前单元（无单元时追加到章标题）
        """
        groups: list[_Group] = []
        current: _Group | None = None
        current_section = ""
        current_item: _Item | None = None

        def open_group(label: str, text: str) -> None:
            nonlocal current, current_section, current_item
            current = _Group(head_label=label, head_text=text)
            groups.append(current)
            current_section = ""
            current_item = None

        for para in paragraphs:
            if para.is_heading and para.heading_level in (LEVEL_TITLE, LEVEL_CHAPTER):
                open_group(para.heading_label, para.text)
                continue

            if current is None:
                # 文档开头没有标题时，用文档名兜底开一个分组
                open_group("", "")

            if para.is_heading and para.heading_level == LEVEL_SECTION:
                current_section = para.heading_label
                current_item = None
                # 节标题本身作为该节第一条内容的前缀保留
                continue

            if para.is_heading and para.heading_level == LEVEL_ARTICLE:
                current_item = _Item(
                    level=LEVEL_ARTICLE,
                    label=para.heading_label,
                    content=para.text,
                    section_label=current_section,
                )
                current.items.append(current_item)
                continue

            # 正文
            if current_item is not None:
                current_item.content += "\n" + para.text
            else:
                current.head_text = (current.head_text + "\n" + para.text).strip()

        return groups

    # ---------- 步骤 4：语义兜底 ----------
    def _similarity(self, text_a: str, text_b: str) -> float:
        """两段文本的余弦相似度；无嵌入能力时返回 1.0（不断开）。"""
        if self.embedding_fn is None:
            return 1.0
        try:
            vecs = self.embedding_fn([text_a, text_b])
            a, b = vecs[0], vecs[1]
            dot = sum(x * y for x, y in zip(a, b))
            na = sum(x * x for x in a) ** 0.5
            nb = sum(y * y for y in b) ** 0.5
            if na == 0 or nb == 0:
                return 1.0
            return float(dot / (na * nb))
        except Exception as exc:  # noqa: BLE001 - 嵌入失败不应中断切分
            logger.warning("计算相似度失败，跳过语义判断：{}", exc)
            return 1.0

    @staticmethod
    def _split_sentences(text: str) -> list[str]:
        """按中文标点切句，保留标点。"""
        parts = re.split(r"(?<=[。！？；])", text)
        return [p for p in (s.strip() for s in parts) if p]

    def _semantic_split_long_text(self, text: str) -> list[str]:
        """对超过 max_size 的单个语义单元做拆分。"""
        sentences = self._split_sentences(text)
        if len(sentences) <= 1:
            # 无标点可切，退化为硬切
            return [
                text[i : i + self.max_size].strip()
                for i in range(0, len(text), self.max_size)
                if text[i : i + self.max_size].strip()
            ]

        pieces: list[str] = []
        buffer = sentences[0]

        for i in range(1, len(sentences)):
            sentence = sentences[i]
            if len(buffer) + len(sentence) > self.max_size:
                pieces.append(buffer.strip())
                buffer = sentence
                continue
            # 已有嵌入能力且缓冲已达最小长度时，按语义相似度决定是否断开
            if self.embedding_fn is not None and len(buffer) >= self.min_size:
                if self._similarity(buffer, sentence) < self.sim_threshold:
                    pieces.append(buffer.strip())
                    buffer = sentence
                    continue
            buffer += sentence

        if buffer.strip():
            pieces.append(buffer.strip())
        return pieces

    def _add_overlap(self, pieces: list[str]) -> list[str]:
        """对同一单元拆出的多个子块补重叠，保留跨块上下文。"""
        if self.overlap <= 0 or len(pieces) <= 1:
            return pieces
        out = [pieces[0]]
        for i in range(1, len(pieces)):
            tail = pieces[i - 1][-self.overlap :]
            out.append(tail + pieces[i])
        return out

    # ---------- 主流程 ----------
    def split(self, doc: ParsedDocument) -> list[Chunk]:
        groups = self._group(doc.paragraphs)
        chunks: list[Chunk] = []

        for group in groups:
            chunks.extend(self._chunk_group(group))

        for i, c in enumerate(chunks):
            c.seq_no = i

        avg = doc.char_count // max(len(chunks), 1)
        logger.info(
            "[语义切分] {} 字 -> {} 个片段，平均 {} 字/片段（章 {}/节 {}/条 {}）",
            doc.char_count,
            len(chunks),
            avg,
            sum(1 for p in doc.paragraphs if p.heading_level == LEVEL_CHAPTER),
            sum(1 for p in doc.paragraphs if p.heading_level == LEVEL_SECTION),
            sum(1 for p in doc.paragraphs if p.heading_level == LEVEL_ARTICLE),
        )
        return chunks

    def _chunk_group(self, group: _Group) -> list[Chunk]:
        """把一章内的语义单元贪心聚合成片段（不跨章）。"""
        head_prefix = group.head_label or group.head_text
        out: list[Chunk] = []

        # 无条文的章：整章作为一个片段（过短则丢弃，避免噪声）
        if not group.items:
            text = group.head_text.strip()
            if len(text) >= min(self.min_size, 40):
                out.append(Chunk(content=text, seq_no=0, section_path=group.head_label))
            return out

        buffer: list[_Item] = []
        buffer_len = 0

        def flush() -> None:
            nonlocal buffer, buffer_len
            if not buffer:
                return
            bodies = [it.content for it in buffer]
            content = "\n".join(bodies)
            if head_prefix and not content.startswith(head_prefix):
                content = f"{head_prefix}\n{content}"
            label = self._path_label(group, buffer)
            out.append(Chunk(content=content.strip(), seq_no=0, section_path=label))
            buffer = []
            buffer_len = 0

        for item in group.items:
            item_len = len(item.content)

            # 单条即超长且缓冲为空：语义兜底拆分
            if item_len > self.max_size and not buffer:
                pieces = self._add_overlap(self._semantic_split_long_text(item.content))
                for k, piece in enumerate(pieces):
                    out.append(
                        Chunk(
                            content=piece,
                            seq_no=0,
                            section_path=self._path_label(group, [item], part=k, total=len(pieces)),
                        )
                    )
                continue

            # 加入后超限：先结算当前缓冲
            if buffer and buffer_len + item_len > self.max_size:
                flush()

            buffer.append(item)
            buffer_len += item_len

        flush()
        return out

    @staticmethod
    def _path_label(
        group: _Group,
        items: list[_Item],
        part: int = 0,
        total: int = 1,
    ) -> str:
        """拼接 section_path：章 > 节 > 条（多条文用 ~ 连接）。"""
        if not items:
            return group.head_label

        first, last = items[0], items[-1]
        if first.label == last.label:
            tail = first.path_tail
        else:
            # 跨节合并时退化为「首条~末条」，避免路径过长
            tail = f"{first.label}~{last.label}"

        if total > 1:
            tail = f"{tail}（第{part + 1}/{total}段）"

        return f"{group.head_label} > {tail}" if group.head_label else tail


def create_splitter(
    strategy: str = "semantic",
    max_size: int = 800,
    min_size: int = 100,
    overlap: int = 50,
    sim_threshold: float = 0.65,
    embedding_fn=None,
) -> Splitter:
    """工厂函数：按策略名创建切分器。

    便于对比实验中通过配置切换切分策略。
    """
    if strategy == "fixed":
        return FixedSplitter(max_size=max_size, overlap=overlap)
    return SemanticSplitter(
        max_size=max_size,
        min_size=min_size,
        overlap=overlap,
        sim_threshold=sim_threshold,
        embedding_fn=embedding_fn,
    )
