"""文档加载器：把不同格式的文件读成纯文本 + 结构信息。

支持：PDF / DOCX / Markdown / TXT
输出统一为 ParsedDocument，其中 paragraphs 保留了段落粒度的信息，
供切分器识别结构层次使用。

结构识别原则（重要）：
  规章类文本的层级由「结构标记」决定，与文本长度无关。
  因此标题判定只看前缀模式：
    第X章 -> level 1（章）
    第X节 -> level 2（节）
    第X条 -> level 3（条）
  「（一）」「1.」等列表项属于条文正文，不构成标题。
  早期版本用「行长 <= 60 字」作为标题判据，会把长条文误判为正文、
  把列表项误判为标题，导致切分边界错乱，已弃用。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from app.utils.logger import get_logger

logger = get_logger(__name__)

# 层级常量
LEVEL_TITLE = 0  # 文档标题
LEVEL_CHAPTER = 1  # 第X章
LEVEL_SECTION = 2  # 第X节
LEVEL_ARTICLE = 3  # 第X条


@dataclass
class Paragraph:
    """一个段落（解析的最小单元）。"""

    text: str
    """段落文本"""

    is_heading: bool = False
    """是否为标题行"""

    heading_level: int = 0
    """标题层级：0=文档标题, 1=章, 2=节, 3=条；非标题为 -1"""

    heading_label: str = ""
    """干净的节点名：章 -> 「第三章 学制与学习年限」；条 -> 「第六条」。
    不含条文正文，可直接用于拼接 section_path。"""


@dataclass
class ParsedDocument:
    """解析后的文档。"""

    title: str
    paragraphs: list[Paragraph] = field(default_factory=list)

    @property
    def full_text(self) -> str:
        """全文拼接，段落间用换行分隔。"""
        return "\n".join(p.text for p in self.paragraphs if p.text.strip())

    @property
    def char_count(self) -> int:
        return len(self.full_text)


# ---------- 结构识别规则 ----------
_CN_NUM = r"[一二三四五六七八九十百零〇\d]+"
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s*(.*)$")
_CHAPTER_RE = re.compile(rf"^(第{_CN_NUM}章)\s*(.*)$")
_SECTION_RE = re.compile(rf"^(第{_CN_NUM}节)\s*(.*)$")
_ARTICLE_RE = re.compile(rf"^(第{_CN_NUM}条)")

# 章名/节名的最大保留长度（避免异常长标题污染 section_path）
_LABEL_MAX = 30


def _strip_markdown(text: str) -> tuple[str, int]:
    """剥离 Markdown 标题符号，返回 (正文, # 数量)。非标题返回 (原文, 0)。"""
    m = _MD_HEADING_RE.match(text.strip())
    if m:
        return m.group(2).strip(), len(m.group(1))
    return text.strip(), 0


def _detect_heading(text: str) -> tuple[bool, int, str]:
    """判断是否为标题行，返回 (是否标题, 层级, 干净标签)。

    关键：先剥离 Markdown 符号，再按「第X章/节/条」结构标记定级；
    这类标记出现即认定为标题，不受行长限制。
    """
    body, hashes = _strip_markdown(text)
    if not body:
        return False, -1, ""

    # 优先按中文结构标记定级（与 Markdown 层级无关）
    m = _CHAPTER_RE.match(body)
    if m:
        num, rest = m.group(1), m.group(2).strip()
        label = f"{num} {rest[:_LABEL_MAX]}".strip() if rest else num
        return True, LEVEL_CHAPTER, label

    m = _SECTION_RE.match(body)
    if m:
        num, rest = m.group(1), m.group(2).strip()
        label = f"{num} {rest[:_LABEL_MAX]}".strip() if rest else num
        return True, LEVEL_SECTION, label

    m = _ARTICLE_RE.match(body)
    if m:
        # 条只保留条号，条文正文归入块内容
        return True, LEVEL_ARTICLE, m.group(1)

    # 无结构标记的 Markdown 标题 = 文档标题
    if hashes:
        return True, LEVEL_TITLE, body[:_LABEL_MAX]

    return False, -1, ""


# ---------- 各格式解析实现 ----------
def _load_pdf(path: Path) -> list[str]:
    """解析 PDF，返回段落列表。"""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    paragraphs: list[str] = []
    for page in reader.pages:
        raw = page.extract_text() or ""
        for block in re.split(r"\n\s*\n", raw):
            for line in block.splitlines():
                line = line.strip()
                if line:
                    paragraphs.append(line)
    return paragraphs


def _load_docx(path: Path) -> list[str]:
    """解析 DOCX，按段落提取。"""
    from docx import Document as DocxDocument

    doc = DocxDocument(str(path))
    paragraphs: list[str] = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            paragraphs.append(text)
    # 表格内容也纳入知识库
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                paragraphs.append(" | ".join(cells))
    return paragraphs


def _load_text(path: Path) -> list[str]:
    """解析纯文本/Markdown。"""
    content = path.read_text(encoding="utf-8", errors="ignore")
    paragraphs: list[str] = []
    for block in re.split(r"\n\s*\n", content):
        for line in block.splitlines():
            if line.strip():
                paragraphs.append(line.rstrip())
    return paragraphs


_LOADERS = {
    "pdf": _load_pdf,
    "docx": _load_docx,
    "doc": _load_docx,
    "md": _load_text,
    "markdown": _load_text,
    "txt": _load_text,
}

SUPPORTED_EXTENSIONS = set(_LOADERS.keys())


def load_document(path: str | Path, title: str | None = None) -> ParsedDocument:
    """加载文档并解析为结构化对象。

    Args:
        path: 文件路径
        title: 文档标题，不传则用文件名

    Returns:
        ParsedDocument 对象

    Raises:
        ValueError: 文件格式不支持
        FileNotFoundError: 文件不存在
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"文件不存在：{path}")

    ext = path.suffix.lstrip(".").lower()
    if ext not in _LOADERS:
        raise ValueError(f"不支持的文件格式：{ext}，支持：{sorted(SUPPORTED_EXTENSIONS)}")

    logger.info("解析文档：{}（格式 {}）", path.name, ext)
    raw_paragraphs = _LOADERS[ext](path)

    paragraphs: list[Paragraph] = []
    for text in raw_paragraphs:
        is_heading, level, label = _detect_heading(text)
        # 标题行剥离 Markdown 符号后再入库，避免污染检索文本
        clean_text = text.strip()
        if is_heading:
            clean_text, _ = _strip_markdown(clean_text)
        paragraphs.append(
            Paragraph(
                text=clean_text,
                is_heading=is_heading,
                heading_level=level if is_heading else -1,
                heading_label=label,
            )
        )

    doc = ParsedDocument(title=title or path.stem, paragraphs=paragraphs)
    logger.info(
        "解析完成：{} 字，{} 段，其中标题 {} 行（章 {} / 节 {} / 条 {}）",
        doc.char_count,
        len(paragraphs),
        sum(1 for p in paragraphs if p.is_heading),
        sum(1 for p in paragraphs if p.heading_level == LEVEL_CHAPTER),
        sum(1 for p in paragraphs if p.heading_level == LEVEL_SECTION),
        sum(1 for p in paragraphs if p.heading_level == LEVEL_ARTICLE),
    )
    return doc
