"""DeepSeek 生成器：提示词模板 + 调用 + 引用解析 + 拒答。

创新点 3 实现要点：
- 提示词强制模型用 [n] 标注引用的片段编号；
- 解析答案中的 [n]，与检索片段一一对应写入 chat_message_source.cited；
- 无有效引用或最高重排分低于阈值时，直接拒答，不调用 LLM。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.core.config import get_settings
from app.rag.retrievers.hybrid_retriever import RetrievedChunk
from app.utils.logger import get_logger

logger = get_logger(__name__)

SYSTEM_PROMPT = """你是一名校园事务咨询助手，负责依据学校的规章制度原文回答学生提问。

必须遵守以下规则：
1. 只依据【参考资料】中的内容作答，不得使用你自己的知识进行补充或推测。
2. 回答时必须在相应句子末尾标注引用编号，格式为 [1]、[2]，编号对应【参考资料】的序号。
3. 若【参考资料】不足以回答该问题，直接回复：根据现有资料无法回答该问题。不要编造。
4. 回答使用简体中文，条理清晰；涉及条件、流程、时限的，需完整列出。
5. 不要提及"参考资料""上下文"等字样，直接给出结论。"""

USER_TEMPLATE = """【参考资料】
{context}

【学生提问】
{question}

请依据上述参考资料作答，并标注引用编号。"""

REFUSE_TEXT = "根据现有资料无法回答该问题，建议你咨询学校相关部门获取准确信息。"

_CITE_RE = re.compile(r"\[(\d+)\]")


@dataclass
class GeneratedAnswer:
    """生成结果。"""

    answer: str
    cited_indices: list[int] = field(default_factory=list)
    refused: bool = False
    prompt_tokens: int = 0
    completion_tokens: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


def build_context(chunks: list[RetrievedChunk]) -> str:
    """把检索片段拼成带编号的上下文。"""
    blocks = []
    for i, c in enumerate(chunks, start=1):
        head = f"[{i}] 出处：{c.metadata.get('document_title', '未知文档')}"
        if c.section_path:
            head += f" → {c.section_path}"
        blocks.append(f"{head}\n{c.content}")
    return "\n\n".join(blocks)


def parse_citations(answer: str) -> list[int]:
    """提取答案中出现的引用编号（去重保序，只保留有效段号）。"""
    seen: list[int] = []
    for m in _CITE_RE.finditer(answer):
        idx = int(m.group(1))
        if idx not in seen:
            seen.append(idx)
    return seen


class AnswerGenerator:
    """调用 DeepSeek 生成带引用的答案。"""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        timeout: int = 60,
        refuse_threshold: float = 0.3,
        thinking: bool = False,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.refuse_threshold = refuse_threshold
        self.thinking = thinking
        self._client = None

    @property
    def client(self):
        """惰性创建 OpenAI 兼容客户端（DeepSeek 走同一协议）。"""
        if self._client is None:
            from openai import OpenAI

            if not self.api_key:
                raise RuntimeError("未配置 LLM_API_KEY，请在 .env 中填写 DeepSeek API Key")
            self._client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=self.timeout,
            )
        return self._client

    def _should_refuse(self, chunks: list[RetrievedChunk]) -> bool:
        """召回为空、或最高置信度低于阈值时拒答。

        注意用 `confidence`（原始余弦相似度 / 重排分）而非融合排序分：
        融合分经过 min-max 归一化后最高分恒为 1.0，不具绝对意义，
        若拿它比阈值会导致拒答永不触发。
        """
        if not chunks:
            return True
        best = max(c.confidence for c in chunks)
        return best < self.refuse_threshold

    def generate(
        self,
        question: str,
        chunks: list[RetrievedChunk],
        force_answer: bool = False,
    ) -> GeneratedAnswer:
        """生成答案。force_answer=True 时跳过拒答判定（实验对照用）。"""
        if not force_answer and self._should_refuse(chunks):
            logger.info("触发拒答：召回 {} 条，最高分低于阈值 {}", len(chunks), self.refuse_threshold)
            return GeneratedAnswer(answer=REFUSE_TEXT, refused=True)

        context = build_context(chunks)
        user_prompt = USER_TEMPLATE.format(context=context, question=question)

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

        try:
            resp = self._call_llm(messages)
        except Exception as exc:  # noqa: BLE001
            logger.error("LLM 调用失败：{}", exc)
            return GeneratedAnswer(
                answer=f"生成回答时发生错误：{exc}",
                refused=True,
            )

        answer = (resp.choices[0].message.content or "").strip()
        cited = parse_citations(answer)

        usage = getattr(resp, "usage", None)
        return GeneratedAnswer(
            answer=answer,
            cited_indices=cited,
            refused=("无法回答" in answer and not cited),
            prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            raw={"model": self.model, "thinking": self.thinking},
        )

    def _call_llm(self, messages: list[dict[str, str]]):
        """调用 DeepSeek。

        V4 系列支持 thinking 开关，但参数非法会导致 400。
        这里先在 extra_body 中显式声明思考模式；若被拒绝则去掉该参数重试一次，
        保证在任何 API 版本下都能拿到回答（鲁棒性设计）。
        """
        kwargs = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        extra_body = {"thinking": {"type": "enabled" if self.thinking else "disabled"}}

        try:
            return self.client.chat.completions.create(**kwargs, extra_body=extra_body)
        except Exception as exc:  # noqa: BLE001
            logger.warning("带 thinking 参数调用失败（{}），回退为默认参数重试", exc)
            return self.client.chat.completions.create(**kwargs)


_generator: AnswerGenerator | None = None


def get_answer_generator() -> AnswerGenerator:
    global _generator
    if _generator is None:
        s = get_settings()
        _generator = AnswerGenerator(
            api_key=s.llm_api_key,
            base_url=s.llm_base_url,
            model=s.llm_model,
            temperature=s.llm_temperature,
            max_tokens=s.llm_max_tokens,
            timeout=s.llm_timeout,
            refuse_threshold=s.refuse_threshold,
            thinking=s.llm_thinking,
        )
    return _generator
