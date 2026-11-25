"""通用工具：文件哈希、时间戳、文本归一化。"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import datetime
from pathlib import Path

_WS_RE = re.compile(r"[ \t\u3000]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")


def file_sha256(path: str | Path, chunk_size: int = 1 << 20) -> str:
    """计算文件 SHA-256，用于秒传与去重。"""
    digest = hashlib.sha256()
    with open(path, "rb") as fp:
        while True:
            block = fp.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def text_sha256(text: str) -> str:
    """计算文本 SHA-256，用于片段级去重。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def now_str(fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    return datetime.now().strftime(fmt)


def normalize_text(text: str) -> str:
    """全角转半角、压缩空白、统一换行，便于检索对齐。"""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _WS_RE.sub(" ", text)
    text = _MULTI_NL_RE.sub("\n\n", text)
    return text.strip()


def safe_filename(name: str) -> str:
    """移除文件名中的非法字符。"""
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "unnamed"
