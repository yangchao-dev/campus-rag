"""CampusAgent 统一入口：一个页面，一个服务，一个端口。

能力：
  · 注册 / 登录 —— 学号 + 姓名对得上学籍库才能建号，密码 pbkdf2 加盐哈希
  · 成绩 / 绩点 / 排名 / 课表 / 校历 / 校园场所 —— 走 SQLite 工具，按登录用户隔离
  · 学校规章制度、办事流程 —— 走 CampusRAG 的混合检索（向量 + BM25 + 重排）
  · 知识库维护 —— 管理员可上传 / 删除文档，索引热重载，不必重启
  · 多轮追问 —— 先改写指代，再路由
  · 流式输出 —— 阶段提示 + 逐字生成

启动：python unified_app.py     然后打开 http://127.0.0.1:8030
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from openai import AsyncOpenAI
from pydantic import BaseModel

import accounts as A
import campus_tools as T
import kb_admin as KB
import obs as OBS
import session_store as S
from page import PAGE

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env")

# CampusRAG 作为检索库复用（不启它的服务，直接 import 它的检索代码）
# 仓库根目录就是 RAG 引擎所在目录，agent/ 的上一级即 app 包的位置
RAG_ROOT = BASE.parent
if str(RAG_ROOT) not in sys.path:
    sys.path.insert(0, str(RAG_ROOT))

MODEL = os.getenv("LLM_MODEL", "deepseek-v4-flash")
PORT = int(os.getenv("AGENT_PORT", "8030"))
HOST = os.getenv("AGENT_HOST", "127.0.0.1")
LOG_LEVEL = os.getenv("LOG_LEVEL", "warning").lower()

# 认证用 HttpOnly Cookie 承载，前端 JS 读不到令牌本体；
# 另发一枚可读的 CSRF Cookie，前端把它回填到请求头，服务端比对两边是否一致。
AUTH_COOKIE = "ca_token"
CSRF_COOKIE = "ca_csrf"
CSRF_HEADER = "x-csrf-token"
# auto：按请求协议自动判断（https 才加 Secure）；true/false 强制
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "auto").lower()

client = AsyncOpenAI(
    api_key=os.getenv("LLM_API_KEY", ""),
    base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com"),
    timeout=120.0,
    max_retries=1,
)

CUR_TERM = T.current_term()
TODAY = datetime.now().strftime("%Y年%m月%d日")

# 会话历史落在 SQLite（chat_turns 表），按 (user_id, session_id) 隔离。
# 不用进程内 dict：重启会丢、多 worker 会串号、多机更不共享。
HISTORY_LIMIT = 6

KB_STATE = {"ready": False, "error": "", "docs": 0, "chunks": 0}



# ==========================================================================
# 一、知识库：复用 CampusRAG 的混合检索
# ==========================================================================

_retriever_lock = threading.Lock()


def get_retriever():
    """取混合检索器单例（内部再惰性加载 bge-m3 与 reranker）。

    这里刻意**不缓存到本模块的变量**：知识库增删文档后
    kb_admin.reload_index() 会 reset 掉 CampusRAG 那边的单例，
    本模块若另存一份引用就会继续用旧索引，表现为「传了文档却查不到」。
    """
    from app.rag.retrievers.hybrid_retriever import get_hybrid_retriever

    with _retriever_lock:
        return get_hybrid_retriever()


def retrieve_sync(question: str, top_k: int = 3):
    return get_retriever().retrieve(question, mode="hybrid_rerank", top_k=top_k)


async def retrieve(question: str, top_k: int = 3) -> tuple[str, list[dict], float]:
    """返回 (拼好的上下文, 引用列表, 最高置信度)。"""
    chunks = await asyncio.to_thread(retrieve_sync, question, top_k)
    if not chunks:
        return "", [], 0.0

    blocks = []
    sources = []
    for i, c in enumerate(chunks, start=1):
        title = c.metadata.get("document_title", "未知文档")
        section = c.section_path or ""
        # 同一篇文档的不同片段会一起被召回，标题都一样；没有小节路径时
        # 用正文开头做标识，来源列表才分得清 [1] 和 [3] 差在哪
        label = section or c.content.strip().split("\n")[0][:26]
        blocks.append(f"[{i}] 出处：{title}" + (f" → {label}" if label else "")
                      + f"\n{c.content}")
        sources.append({"index": i, "title": title, "section": label})

    best = max(float(c.confidence) for c in chunks)
    return "\n\n".join(blocks), sources, best


NORM_PROMPT = """把下面的学生问题改写成用于检索学校规章制度的检索词。

要求：只输出检索词，用空格分隔，不要解释，不要回答；
去掉“我/我的/这学期/多少”这类口语成分，把口语换成书面语
（例如“挂了”换成“不及格”，“保研”换成“推荐免试”，“处分”保留）。

示例：
问题：我高数挂了还能重修吗 -> 课程 不及格 重修 条件
问题：宿舍能用大功率电器吗 -> 宿舍 大功率电器 违规 处理
问题：这个月生活费不够了能缓交学费吗 -> 缓缴学费 办理 条件

问题：{question} ->"""


async def normalize_query(question: str) -> str:
    """把口语问题压成检索词，只在检索置信度不足时用。"""
    try:
        resp = await client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": NORM_PROMPT.format(question=question)}],
            temperature=0,
        )
        out = _clean_question(resp.choices[0].message.content or "")
    except Exception:                              # noqa: BLE001
        return ""
    return out if 0 < len(out) <= 60 else ""


async def retrieve_knowledge(question: str, top_k: int, threshold: float
                             ) -> tuple[str, list[dict], float]:
    """先按原问题检索；置信度不够时，用检索词重试一次，取更好的那次。"""
    ctx, sources, best = await retrieve(question, top_k)
    if best >= threshold:
        return ctx, sources, best

    nq = await normalize_query(question)
    if nq and nq != question:
        ctx2, sources2, best2 = await retrieve(nq, top_k)
        if best2 > best:
            return ctx2, sources2, best2
    return ctx, sources, best


async def warmup() -> None:
    """启动后台预热，别让第一个用户等模型加载。"""
    try:
        t0 = time.time()
        await asyncio.to_thread(retrieve_sync, "重修申请需要什么材料", 1)
        from app.core.config import get_settings

        s = get_settings()
        st = await asyncio.to_thread(KB.stats)      # 文档/片段数取真值，不写死
        KB_STATE.update(ready=True, error="", docs=st["documents"], chunks=st["vectors"])
        print(f"[KB] 检索引擎就绪，用时 {time.time() - t0:.1f}s，"
              f"文档 {st['documents']} / 片段 {st['vectors']}，"
              f"阀值 {s.refuse_threshold}", flush=True)
    except Exception as exc:                       # noqa: BLE001
        KB_STATE.update(ready=False, error=f"{type(exc).__name__}: {exc}")
        print(f"[KB] 预热失败：{exc}", flush=True)


def kb_threshold() -> float:
    try:
        from app.core.config import get_settings

        return float(get_settings().refuse_threshold)
    except Exception:                              # noqa: BLE001
        return 0.72


# ==========================================================================
# 二、问题改写（多轮）
# ==========================================================================

CONDENSE_PROMPT = """你在帮一个校园问答系统整理用户的问题。

【最近几轮对话】
{history}

【用户这一轮的新问题】
{question}

任务：如果新问题里有"它/那门课/那个/上面说的"这类指代，或者省略了主语，请结合对话把它补全成一句能独立看懂的问题；如果新问题本来就能独立看懂，就原样输出。

要求：
1. 只输出这一句问题，不要回答问题，不要解释，不要加引号、不要加"改写后："之类的前缀；
2. 不要编造对话里没有出现过的课程名或数字；
3. 保持用户原本的语气，不要扩写成一长段；
4. 只有当新问题**依赖上文才能看懂**时才改写。问的是通用流程、规定、名词解释（例如"重修要办什么手续""图书馆几点关门"），
   哪怕上文刚聊过某门课，也必须原样输出，不要给它加上课程名。

示例（假设上文刚聊过"数据库原理与技术"）：
新问题：那学分呢？        -> 数据库原理与技术的学分是多少？
新问题：它及格了吗？      -> 数据库原理与技术及格了吗？
新问题：重修要办什么手续？ -> 重修要办什么手续？"""


def _clean_question(text: str) -> str:
    t = (text or "").strip().split("\n")[0].strip()
    for lq, rq in (("“", "”"), ('"', '"'), ("「", "」")):
        if len(t) > 1 and t.startswith(lq) and t.endswith(rq):
            t = t[1:-1].strip()
    return t


async def condense(question: str, history: list[tuple[str, str]]) -> str:
    if not history:
        return question
    hist_text = "\n".join(f"用户：{q}\n回答：{a[:120]}" for q, a in history[-HISTORY_LIMIT:])
    try:
        resp = await client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user",
                       "content": CONDENSE_PROMPT.format(history=hist_text, question=question)}],
            temperature=0,
        )
        out = _clean_question(resp.choices[0].message.content or "")
    except Exception:                              # noqa: BLE001
        return question
    if not out or len(out) > 50 or out == question:
        return question
    return out


# ==========================================================================
# 三、路由
# ==========================================================================

ROUTE_PROMPT = """你是一个校园问答系统的路由器，负责判断用户问题该查哪种数据源。

可选标签只有三个：
- data：需要查数据库。涉及个人的成绩、绩点、学分、排名、课表、某天上什么课；
  以及校园场所的开放时间与位置（图书馆、食堂、体育馆、校医院、快递站、浴室、超市）、
  校历时间（开学、放假、考试周）。这些答案都在结构化数据里。
- knowledge：需要查文档。涉及学校规章制度的原文与解释、办事流程、奖惩办法、
  学籍管理、助学贷款、评优评先、宿舍与实验室管理规定。
- both：两者都需要。既涉及个人数据，又需要规则或流程说明。

判断经验：
- 只要问题提到了"我/我这学期/我某门课"的具体情况，就一定要先查 data 确认事实，
  哪怕它后面还接着问"能不能/怎么办"。这类问题通常是 both。
- 只问"流程、规定、怎么办"而没提任何个人信息，才是 knowledge。
- 问"几点开门/在哪/什么时候放假"是 data，不是 knowledge。

示例：
问题：我这学期绩点多少？ -> data
问题：我明天几节课？ -> data
问题：图书馆几点关门？ -> data
问题：什么时候放寒假？ -> data
问题：重修要交什么材料？ -> knowledge
问题：必修课挂科会影响评奖学金吗？ -> knowledge
问题：校园卡丢了怎么补办？ -> knowledge
问题：我高数挂了还能重修吗？ -> both
问题：我这学期绩点 2.4，能申请保研吗？ -> both

用户问题：{question}

只输出一个标签词，不要标点、不要解释、不要输出其他任何内容。"""

VALID_ROUTES = {"data", "knowledge", "both"}


async def route(question: str) -> str:
    try:
        resp = await client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": ROUTE_PROMPT.format(question=question)}],
            temperature=0,
        )
        raw = resp.choices[0].message.content or ""
    except Exception:                              # noqa: BLE001
        return "both"
    label = re.sub(r"[^a-z]", "", raw.strip().lower())
    return label if label in VALID_ROUTES else "both"


# ==========================================================================
# 四、数据路：function calling
# ==========================================================================

def tool_system(me: dict) -> str:
    profile = T.student_profile(me["student_id"])
    return f"""你是校园数据查询助手。当前学生：{profile.get('name', '')}，学号 {me['student_id']}，{profile.get('class_name', '')}。
今天是 {TODAY}，当前学期是 {CUR_TERM}。

规则：
1. 需要数据时必须调用工具，不要凭记忆回答；一次可以调用多个工具。
2. 学号用上面给出的，不要向用户反问，也不要编造。
3. 问绩点、排名、学期趋势，用 query_gpa_summary；只有问具体某门课分数才用 query_scores。
4. 问班级人数、班级平均分、班级排名，用 query_class_stats。
5. 问课表用 query_schedule；问场所时间用 query_campus_place；问校历用 query_calendar。"""


async def run_tools(question: str, me: dict,
                    no_cards: bool = False) -> tuple[str, list[dict], list[dict]]:
    """让模型自己挑工具，最多 3 轮。

    返回（拼好的结果文本, 调用记录, 卡片列表）。
    卡片是工具一次性算出来的结构化事实，前端直接渲染，
    模型不再负责把这些数字复述一遍——它抄错一个数字，整份回答就废了。
    """
    messages: list[dict] = [
        {"role": "system", "content": tool_system(me)},
        {"role": "user", "content": question},
    ]
    used: list[dict] = []
    cards: list[dict] = []

    for _ in range(3):
        resp = await client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=T.TOOL_SPECS,
            temperature=0,
        )
        msg = resp.choices[0].message
        if not msg.tool_calls:
            break

        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in msg.tool_calls
            ],
        })

        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            # 学号只从令牌对应的账号里取，绝不信前端传上来的值
            result, card = await asyncio.to_thread(
                T.call_tool_ex, tc.function.name, args, me["student_id"])
            used.append({"name": tc.function.name, "args": args, "result": result})
            if card:
                cards.append(card)
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})

    if no_cards:
        cards = []              # A/B 对照实验用：只关掉卡片提示，工具照常算
    if not used:
        return "", used, cards

    blocks = []
    for u in used:
        arg_text = "，".join(f"{k}={v}" for k, v in u["args"].items()) or "无参数"
        blocks.append(f"【{u['name']}（{arg_text}）】\n{u['result']}")
    return "\n\n".join(blocks), used, cards


# ==========================================================================
# 五、合成
# ==========================================================================

def compose_system(me: dict) -> str:
    if me.get("student_id"):
        profile = T.student_profile(me["student_id"])
        who = (f"当前学生：{profile.get('name', '')}（学号 {me['student_id']}，"
               f"{profile.get('class_name', '')}）。")
    else:
        who = "当前登录者：知识库管理员（不绑定学号，不能查询个人成绩与课表）。"
    return f"""你是赣南科技学院的校园智能助手，说话直接、准确、有条理。
今天是 {TODAY}，当前学期是 {CUR_TERM}。
{who}"""


CARD_LABEL = {
    "stat": "关键指标卡（绩点 / 加权 / 排名 / 学分等）",
    "trend": "各学期绩点走势图",
    "table": "成绩明细表格",
    "schedule": "按星期排列的课表",
    "places": "场所名称、开放时间与位置",
    "timeline": "日期时间轴",
}


def build_compose_prompt(question: str, data_ctx: str, know_ctx: str,
                         sources: list[dict], kb_low: bool, route_label: str,
                         cards: list[dict] | None = None) -> str:
    if sources:
        table = "\n".join(f"[{s['index']}] {s['title']}" + (f" · {s['section']}" if s['section'] else "")
                          for s in sources)
        cite_rule = (
            "3. 引用规章时用 [n] 标在句末，**只能使用下面列出的编号**，不要自造；\n"
            "4. 正文之后另起一节「参考来源」，把引用过的编号逐条列出；\n\n"
            f"【可用引用编号】\n{table}"
        )
    else:
        cite_rule = "3. 没有可用引用编号，正文里不要出现 [n]；"

    blocks = []
    if route_label in ("data", "both"):
        blocks.append("【数据库查询结果】\n" + (data_ctx or "（没有查到数据）"))
    if route_label in ("knowledge", "both"):
        blocks.append("【规章文档摘录】\n" + (know_ctx or "（规章库没有检索到相关内容）"))

    # 有卡片时改变正文的写法：数字交给卡片，正文只负责解读。
    #
    # 这里必须给「硬上限」，不能只写「不要罗列」。
    # 实测：只写「不要逐条罗列」时，模型确实不再排比，但会用散文把每一门课、
    # 每一个教室重新讲一遍（课表那题 930 字），等于把卡片省下的字数又补回来了。
    # 明确的字数上限是唯一有效的手段，而且它顺带把生成时间砍下来了。
    card_note = ""
    if cards:
        shown = "、".join(dict.fromkeys(CARD_LABEL.get(c["kind"], c["kind"]) for c in cards))
        if sources:
            card_note = (
                f"\n【已展示的卡片】\n{shown} 已以卡片形式显示在学生面前。正文分两部分写：\n"
                "· 数据解读：**合计不超过 120 字**，只讲结论、趋势、风险。禁止重复卡片上的字段值"
                "（课程名、教师、教室、上课时间、绩点、加权分、学分、排名、日期、开放时间），一个都不要重复；"
                "需要指向具体条目时用「周三那两节」「第 4 周之后」这类概括说法。\n"
                "· 规章与建议：不受字数限制，按需展开，照常用 [n] 引用。\n"
            )
        else:
            # 纯数据问题：没有规章要讲，再让模型自由发挥就只剩水话。
            # 硬压到 150 字以内，回答短、生成快，用户要看细节就去看卡片。
            card_note = (
                f"\n【已展示的卡片】\n{shown} 已以卡片形式完整显示在学生面前，学生能直接看到每一条明细。\n"
                "这是**纯数据问题，没有规章要讲**，所以正文总共不超过 150 字：\n"
                "· 一个结论 + 至多 2 条可执行建议，不分小节、不加小标题；\n"
                "· 禁止重复卡片上的字段值（课程名、教师、教室、上课时间、绩点、加权分、学分、"
                "排名、日期、开放时间），一个都不要重复，需要指向时用「周三那两节」这类概括。\n"
            )

    return f"""请基于下面的信息回答学生的问题。

{chr(10).join(blocks)}
{card_note}
要求：
1. 只使用上面的信息，不要补充没有出现的数字、时间、条款；
2. 成绩、绩点、学分、课表必须与数据库结果完全一致，不要心算改写；
3. 回答用中文，分点或小标题，简洁；涉及时间地点要给具体值；
{cite_rule}
5. 信息不足时，明确说明缺什么，并建议去哪个部门或系统确认，不要含糊其辞；
6. 规章摘录如果与问题无关，**不要为了凑引用而引用**，直接说规章库里没有相关规定。

学生问题：{question}"""


async def stream_compose(question: str, data_ctx: str, know_ctx: str,
                         sources: list[dict], kb_low: bool, route_label: str,
                         me: dict, cards: list[dict] | None = None):
    prompt = build_compose_prompt(question, data_ctx, know_ctx, sources, kb_low,
                                  route_label, cards)
    stream = await client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "system", "content": compose_system(me)},
                  {"role": "user", "content": prompt}],
        temperature=0.3,
        stream=True,
    )
    async for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta.content
        if delta:
            yield delta


# ==========================================================================
# 六、主流程
# ==========================================================================

async def stream_answer(question: str, me: dict, session_id: str = "default",
                        rid: str = "-", no_cards: bool = False):
    """事件流：stage / meta / context / delta / done。

    每个阶段都记耗时（rid 贯穿日志与响应头），
    这样「为什么慢」不用猜，看 /api/stats/latency 就知道卡在哪一段。
    """
    uid = me["user_id"]
    student_id = me.get("student_id") or ""
    t_all = time.perf_counter()
    last = t_all
    timings: dict[str, float] = {}

    def take(key: str) -> None:
        """记下「距上一次 take」的秒数，等于这一段自己的耗时。"""
        nonlocal last
        now = time.perf_counter()
        timings[key] = timings.get(key, 0.0) + (now - last)
        last = now

    async def finish(chunks: list[str], sources: list[dict], cards: list[dict],
                     label: str) -> dict:
        """写库 + 记日志 + 拼 done 事件（三个 return 点共用）。"""
        final = "".join(chunks)
        timings["total"] = time.perf_counter() - t_all
        await asyncio.to_thread(S.append, uid, session_id, question, final)
        await asyncio.to_thread(OBS.log, rid, uid, question, label, timings,
                                len(final), len(cards))
        print(f"[ask] rid={rid} route={label} total={timings['total']:.2f}s "
              + " ".join(f"{k}={v:.2f}s" for k, v in timings.items() if k != "total")
              + f" chars={len(final)} cards={len(cards)}", flush=True)
        return {"type": "done", "sources": sources, "answer": final,
                "cards": cards, "timings": {k: round(v, 2) for k, v in timings.items()},
                "rid": rid}

    # 历史从库里读：重启不丢、多 worker 不串号
    hist = await asyncio.to_thread(S.load, uid, session_id, HISTORY_LIMIT)
    take("history")

    yield {"type": "stage", "text": "理解问题"}
    q2 = await condense(question, hist)
    take("condense")

    yield {"type": "stage", "text": "判断该查哪边"}
    label = await route(q2)
    take("route")

    # 管理员账号不绑学号：纯个人数据问题直接说明，混合问题降级成只查规章
    if not student_id and label == "data":
        final = ("当前登录的是知识库管理员账号，没有绑定学号，查不到个人成绩、绩点与课表。\n\n"
                 "用学生账号（学号 + 姓名注册）后登录再问这类问题即可。")
        yield {"type": "meta", "route": "data", "rewritten": q2, "question": question}
        yield {"type": "delta", "text": final}
        yield await finish([final], [], [], "data")
        return
    if not student_id and label == "both":
        label = "knowledge"

    yield {"type": "stage", "text": "查询数据" if label == "data"
           else ("检索规章" if label == "knowledge" else "同时查数据和规章")}
    yield {"type": "meta", "route": label, "rewritten": q2, "question": question}

    data_ctx, used, cards = "", [], []
    know_ctx, sources, best = "", [], 0.0

    if label == "both":
        # 取数和检索互不依赖，并发跑，省掉一半等待
        data_task = asyncio.create_task(run_tools(q2, me, no_cards))
        kb_task = asyncio.create_task(retrieve_knowledge(q2, top_k=3, threshold=0.40))
        data_ctx, used, cards = await data_task
        know_ctx, sources, best = await kb_task
        kb_low = best < 0.40
    elif label == "data":
        data_ctx, used, cards = await run_tools(q2, me, no_cards)
        kb_low = True
    else:
        # 纯规章问题：阈值严格，宁可不答也不编
        know_ctx, sources, best = await retrieve_knowledge(q2, top_k=4, threshold=kb_threshold())
        kb_low = best < kb_threshold()
    take("query")

    if kb_low:
        know_ctx, sources = "", []

    yield {"type": "context", "data": data_ctx, "knowledge": know_ctx,
           "tools": used, "kb_score": round(best, 3), "cards": cards}

    # 只问了规章、但库里确实没有 → 直接老实说，不花钱让模型编
    if label == "knowledge" and kb_low:
        final = ("根据学校规章库现有资料，没能找到与这个问题直接相关的规定。\n\n"
                 "建议你到对应部门确认：学籍与成绩问题找教务处，奖助贷与处分找学生工作处，"
                 "宿舍与校园卡找后勤服务集团；也可以把问题换个说法再问一次。")
        yield {"type": "delta", "text": final}
        yield await finish([final], [], cards, label)
        return

    yield {"type": "stage", "text": "生成回答"}
    parts: list[str] = []
    async for piece in stream_compose(q2, data_ctx, know_ctx, sources, kb_low, label,
                                      me, cards):
        parts.append(piece)
        yield {"type": "delta", "text": piece}
    take("compose")

    yield await finish(parts, sources, cards, label)


async def answer(question: str, me: dict, session_id: str = "default",
                 rid: str = "-", no_cards: bool = False) -> dict:
    """非流式包装，命令行和 /api/ask 共用。"""
    out = {"question": question, "rewritten": question, "route": "-",
           "answer": "", "data": "", "knowledge": "", "sources": [], "tools": [],
           "cards": [], "timings": {}}
    async for ev in stream_answer(question, me, session_id, rid, no_cards):
        t = ev["type"]
        if t == "meta":
            out["rewritten"] = ev["rewritten"]
            out["route"] = ev["route"]
        elif t == "context":
            out["data"] = ev["data"]
            out["knowledge"] = ev["knowledge"]
            out["tools"] = ev["tools"]
            out["kb_score"] = ev.get("kb_score", 0)
        elif t == "delta":
            out["answer"] += ev["text"]
        elif t == "done":
            out["sources"] = ev["sources"]
            out["cards"] = ev.get("cards") or []
            out["timings"] = ev.get("timings") or {}
    return out


# ==========================================================================
# 七、HTTP 接口
# ==========================================================================

app = FastAPI(
    title="CampusAgent 校园智能助手",
    description="校园问答（成绩/课表/规章）+ 账号体系 + 知识库维护。"
                "带锁图标的接口需要先登录，请求头带 Authorization: Bearer <token>。",
    version="1.0.0",
)


class AskReq(BaseModel):
    question: str
    session_id: str = "default"
    # 仅用于延迟 A/B 对照（关掉结构化卡片提示）。正常调用不要传。
    no_cards: bool = False


class RegisterReq(BaseModel):
    student_id: str
    name: str
    password: str


class LoginReq(BaseModel):
    account: str
    password: str


class PasswordReq(BaseModel):
    old_password: str
    new_password: str


class ResetReq(BaseModel):
    account: str
    new_password: str


class SessionReq(BaseModel):
    session_id: str = "default"


# ---------------------------- Cookie 与 CSRF ----------------------------

def _is_secure(request: Request) -> bool:
    """Cookie 该不该带 Secure。

    auto 模式下按实际协议判断：本地 http://127.0.0.1 永远不可能是 https，
    如果无脑加 Secure，浏览器会直接丢掉这枚 Cookie —— 表现就是「点了登录、
    提示成功、下一个请求又未登录」。这是自测最容易踩的坑，所以写成自适应。
    """
    if COOKIE_SECURE in ("true", "1", "yes"):
        return True
    if COOKIE_SECURE in ("false", "0", "no"):
        return False
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return proto == "https" or request.url.scheme == "https"


def _set_auth_cookies(resp, token: str, request: Request) -> None:
    secure = _is_secure(request)
    resp.set_cookie(AUTH_COOKIE, token, max_age=A.TOKEN_TTL, httponly=True,
                    samesite="lax", secure=secure, path="/")
    # 双提交令牌：前端 JS 要读出来回填请求头，所以这枚不能 HttpOnly
    resp.set_cookie(CSRF_COOKIE, secrets.token_urlsafe(24), max_age=A.TOKEN_TTL,
                    httponly=False, samesite="lax", secure=secure, path="/")


def _clear_auth_cookies(resp) -> None:
    resp.delete_cookie(AUTH_COOKIE, path="/")
    resp.delete_cookie(CSRF_COOKIE, path="/")


def _token_from(request: Request) -> tuple[str, bool]:
    """返回 (令牌, 是否来自 Authorization 头)。

    两条认证通道：
    · Cookie —— 浏览器正常使用，JS 读不到令牌本体，XSS 也偷不走；
    · Authorization: Bearer —— /docs 的 Try it out 和命令行脚本用。
    后者顺带有个副作用：带了它说明请求由代码手动发起，不是浏览器自动行为，
    天然免疫 CSRF，所以下面直接跳过校验。
    """
    auth = request.headers.get("authorization", "").strip()
    if auth:
        return (auth[7:].strip() if auth[:7].lower() == "bearer " else auth), True
    return request.cookies.get(AUTH_COOKIE, ""), False


@app.middleware("http")
async def guard(request: Request, call_next):
    """CSRF 校验 + 安全响应头 + 令牌滑动续期，一次中间件干三件事。

    CSRF 为什么这么挡得住：跨站页面能让浏览器自动带 Cookie，但带不了自定义头
    （自定义头会触发预检，而这里不发 CORS 放行）。所以「令牌放 Cookie + 写操作
    必须带 X-CSRF-Token 且与同名 Cookie 一致」就能同时挡住跨站请求伪造。
    """
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        _, via_header = _token_from(request)
        if not via_header and request.url.path not in ("/api/auth/login", "/api/auth/register"):
            cookie_val = request.cookies.get(CSRF_COOKIE, "")
            sent = request.headers.get(CSRF_HEADER, "")
            if not cookie_val or not secrets.compare_digest(cookie_val, sent):
                return JSONResponse({"detail": "页面状态已过期，请刷新后重试"}, status_code=403)

    response = await call_next(request)

    # 滑动续期：剩下不到一半就换一张新令牌，常用的人不会某天突然被踢下线
    new_token = getattr(request.state, "renew_token", None)
    if new_token:
        _set_auth_cookies(response, new_token, request)

    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


# ---------------------------- 鉴权依赖 ----------------------------

async def current_user(request: Request) -> dict:
    """解析当前用户：Cookie 优先，其次 Authorization 头，失败一律 401。"""
    token, via_header = _token_from(request)
    user = await asyncio.to_thread(A.user_from_token, token)
    if user is None:
        raise HTTPException(status_code=401, detail="登录已失效，请重新登录")
    if not via_header and A.token_exp_left(token) < A.TOKEN_TTL // 2:
        request.state.renew_token = A.renew_token(user["user_id"])
    return user


async def admin_user(user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


@app.on_event("startup")
async def _startup() -> None:
    A.init_schema()
    S.init_schema()
    OBS.init_schema()
    await asyncio.to_thread(A.ensure_admin)
    await asyncio.to_thread(S.purge, 30)      # 清掉 30 天前的历史，表别无限长
    await asyncio.to_thread(OBS.purge, 90)    # 埋点留 90 天，够做趋势
    asyncio.create_task(warmup())


# ---------------------------- 账号 ----------------------------

@app.post("/api/auth/register", tags=["账号"])
async def auth_register(req: RegisterReq, request: Request) -> JSONResponse:
    """学号 + 姓名 + 密码注册。姓名必须与学籍库一致，防止冒用他人学号。"""
    try:
        user, token = await asyncio.to_thread(
            A.register, req.student_id, req.name, req.password)
    except A.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    resp = JSONResponse({"user": user})
    _set_auth_cookies(resp, token, request)
    return resp


@app.post("/api/auth/login", tags=["账号"])
async def auth_login(req: LoginReq, request: Request) -> JSONResponse:
    try:
        user, token = await asyncio.to_thread(A.login, req.account, req.password)
    except A.AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    resp = JSONResponse({"user": user})
    _set_auth_cookies(resp, token, request)
    return resp


@app.post("/api/auth/logout", tags=["账号"])
async def auth_logout() -> JSONResponse:
    """退出登录：清掉两枚 Cookie。令牌本身是无状态的，服务端不留会话表。"""
    resp = JSONResponse({"ok": True})
    _clear_auth_cookies(resp)
    return resp


@app.post("/api/auth/password", tags=["账号"])
async def auth_password(req: PasswordReq, request: Request,
                        user: dict = Depends(current_user)) -> JSONResponse:
    """自助改密码。旧密码必须对；改完其他设备的令牌立即失效，本机换新令牌续上。"""
    try:
        await asyncio.to_thread(A.change_password, user["user_id"],
                                req.old_password, req.new_password)
    except A.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    resp = JSONResponse({"ok": True, "message": "密码已修改，其他设备需重新登录"})
    _set_auth_cookies(resp, A.renew_token(user["user_id"]), request)
    return resp


@app.post("/api/auth/reset", tags=["账号"])
async def auth_reset(req: ResetReq, user: dict = Depends(admin_user)) -> dict:
    """管理员重置学生密码（学生忘了密码时唯一的自助恢复途径）。"""
    target = req.account.strip()
    if target in (user.get("account"), user.get("student_id")):
        raise HTTPException(status_code=400,
                            detail="这是你自己的账号，请用「修改密码」并输入原密码")
    try:
        return await asyncio.to_thread(A.reset_password, target, req.new_password)
    except A.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/auth/me", tags=["账号"])
async def auth_me(user: dict = Depends(current_user)) -> dict:
    return {"user": user, "term": CUR_TERM, "today": TODAY, "kb_ready": KB_STATE["ready"]}


@app.post("/api/session/clear", tags=["问答"])
async def session_clear(req: SessionReq, user: dict = Depends(current_user)) -> dict:
    """清空某个会话的历史（前端「新对话」用，顺带把库里的行删掉）。"""
    n = await asyncio.to_thread(S.clear, user["user_id"], req.session_id)
    return {"cleared": n}


# ---------------------------- 问答 ----------------------------

@app.get("/api/health")
async def health() -> dict:
    return {
        "ok": True,
        "kb_ready": KB_STATE["ready"],
        "kb_error": KB_STATE["error"],
        "term": CUR_TERM,
        "tools": list(T.TOOL_MAP),
        "model": MODEL,
        "auth": True,
    }


@app.get("/api/profile", tags=["问答"])
async def profile(user: dict = Depends(current_user)) -> dict:
    sid = user.get("student_id")
    if not sid:
        return {"student_id": "", "name": user["display_name"], "class_name": "知识库管理员",
                "major": "不绑定学号", "term": CUR_TERM, "gpa": None, "credits": 0,
                "courses": 0, "rank": "—", "today": TODAY, "role": user["role"],
                "kb_ready": KB_STATE["ready"], "admin": True,
                "docs": KB_STATE["docs"], "chunks": KB_STATE["chunks"]}
    p = await asyncio.to_thread(T.student_profile, sid)
    p["today"] = TODAY
    p["kb_ready"] = KB_STATE["ready"]
    p["role"] = user["role"]
    p["admin"] = user["role"] == "admin"
    return p


@app.post("/api/ask", tags=["问答"])
async def ask(req: AskReq, user: dict = Depends(current_user)) -> dict:
    q = req.question.strip()
    rid = secrets.token_hex(4)
    if not q:
        return {"route": "-", "answer": "请输入问题", "sources": [], "rid": rid}
    try:
        out = await answer(q, user, req.session_id, rid, req.no_cards)
        out["rid"] = rid
        return out
    except Exception as exc:                       # noqa: BLE001
        return {"route": "error", "answer": f"出错了：{type(exc).__name__}: {exc}",
                "sources": [], "rid": rid}


@app.post("/api/ask_stream", tags=["问答"])
async def ask_stream(req: AskReq, user: dict = Depends(current_user)) -> StreamingResponse:
    q = req.question.strip()
    rid = secrets.token_hex(4)

    async def gen():
        if not q:
            yield f"data: {json.dumps({'type': 'delta', 'text': '请输入问题'}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'sources': []}, ensure_ascii=False)}\n\n"
            return
        try:
            async for ev in stream_answer(q, user, req.session_id, rid, req.no_cards):
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        except Exception as exc:                   # noqa: BLE001
            msg = f"出错了：{type(exc).__name__}: {exc}"
            yield f"data: {json.dumps({'type': 'delta', 'text': msg}, ensure_ascii=False)}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'sources': []}, ensure_ascii=False)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
        "Connection": "keep-alive",
        "X-Request-ID": rid,
    })


@app.get("/", response_class=HTMLResponse)
async def index() -> str:
    return PAGE


# ==========================================================================
# 八、知识库维护（仅管理员）
#
# 为什么要管理员：规章库是全校学生共用的答案依据。谁都能删文档，
# 学生一句「资料不足」就再也没法追。
# ==========================================================================

def _sync_kb_state() -> None:
    """索引变更后刷新页面上的「文档 / 片段」计数。"""
    try:
        st = KB.stats()
        KB_STATE.update(ready=True, error="", docs=st["documents"], chunks=st["vectors"])
    except Exception as exc:                       # noqa: BLE001
        KB_STATE["error"] = f"{type(exc).__name__}: {exc}"


@app.get("/api/kb/docs", tags=["知识库"])
async def kb_docs(user: dict = Depends(admin_user)) -> dict:
    """列出全部文档与索引统计。"""
    docs = await asyncio.to_thread(KB.list_docs)
    st = await asyncio.to_thread(KB.stats)
    return {"docs": docs, "stats": st}


@app.post("/api/kb/upload", tags=["知识库"])
async def kb_upload(file: UploadFile = File(...),
                    user: dict = Depends(admin_user)) -> dict:
    """上传一份文档并立即索引（切分 → 向量化 → 入库 → 热重载）。"""
    data = await file.read()
    try:
        res = await asyncio.to_thread(KB.upload, file.filename or "upload", data)
    except KB.KbError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await asyncio.to_thread(_sync_kb_state)
    return res


@app.delete("/api/kb/docs/{doc_id}", tags=["知识库"])
async def kb_delete(doc_id: int, user: dict = Depends(admin_user)) -> dict:
    """删除文档及其全部片段、向量。"""
    try:
        res = await asyncio.to_thread(KB.delete, doc_id)
    except KB.KbError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await asyncio.to_thread(_sync_kb_state)
    return res


@app.post("/api/kb/reload", tags=["知识库"])
async def kb_reload(user: dict = Depends(admin_user)) -> dict:
    """手动重建内存索引（换过向量库文件、或怀疑索引不新鲜时用）。"""
    ms = await asyncio.to_thread(KB.reload_index)
    await asyncio.to_thread(_sync_kb_state)
    return {"reload_ms": ms}


# ==========================================================================
# 九、运行观测
# ==========================================================================

@app.get("/api/stats/latency", tags=["观测"])
async def stats_latency(days: int = 7, limit: int = 2000,
                        user: dict = Depends(admin_user)) -> dict:
    """问答延迟分位数与分阶段拆解（毫秒）。

    这是「为什么慢」的唯一答案来源：如果 p95 里 compose 占大头，
    那是大模型生成慢，优化方向是缩短回答；如果 query 占大头，
    那是工具调用串了太多轮，该合并。
    """
    return await asyncio.to_thread(OBS.latency, days, limit)


if __name__ == "__main__":
    print(f"CampusAgent 启动：http://{HOST}:{PORT}")
    print(f"学期：{CUR_TERM}　模型：{MODEL}　日志：{LOG_LEVEL}")
    if HOST not in ("127.0.0.1", "localhost"):
        print("提示：已监听非本机地址，公网暴露前请确认已挂 Nginx + HTTPS")
    uvicorn.run(
        app,
        host=HOST,
        port=PORT,
        log_level=LOG_LEVEL,
        # 挂在 Nginx 后面时，真实 IP 与 http/https 协议由代理头传进来；
        # 不信任代理头会导致 Cookie 的 Secure 判断和访问日志里的 IP 全错。
        proxy_headers=True,
        forwarded_allow_ips=os.getenv("TRUSTED_PROXIES", "127.0.0.1"),
        server_header=False,        # 不回 Server: uvicorn，少暴露一点版本信息
    )
