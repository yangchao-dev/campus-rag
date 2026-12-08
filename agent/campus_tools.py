"""校园数据查询工具集。

这一个文件是「数据能力」的唯一实现：成绩、绩点、课表、校园服务、校历。
两个地方共用它：
  - unified_app.py        统一问答服务（Agent 直接 import）
  - mcp_server.py         MCP 服务端（薄封装，保留 MCP 对外暴露能力）

所有 SQL 一律参数化；所有计算（加权、绩点、排名）都在数据库侧完成，
不交给大模型心算。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
DB = BASE / "data" / "campus.db"

WEEKDAYS = {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五",
            6: "周六", 7: "周日"}


# --------------------------------------------------------------------------
# 基础设施
# --------------------------------------------------------------------------

def _query(sql: str, params: tuple = ()) -> list[dict]:
    """执行查询并返回 dict 列表。连接用完即关，避免长连接占锁。"""
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def current_term(now: datetime | None = None) -> str:
    """按当前日期推算学期，不写死。

    9 月—次年 1 月为第一学期，2—8 月为第二学期。
    """
    now = now or datetime.now()
    if now.month >= 9:
        return f"{now.year}-{now.year + 1}学年第一学期"
    if now.month == 1:
        return f"{now.year - 1}-{now.year}学年第一学期"
    return f"{now.year - 1}-{now.year}学年第二学期"


def _norm_term(term: str) -> str:
    """把「这学期 / 本学期 / 空」统一成标准学期名。"""
    t = (term or "").strip()
    if not t or any(k in t for k in ("这学期", "本学期", "当前", "现在")):
        return current_term()
    return t


def _norm_weekday(weekday: str) -> int | None:
    """把「周一 / 星期一 / 1」统一成 1-7，无法识别返回 None。"""
    w = (weekday or "").strip()
    if not w:
        return None
    w = w.replace("星期", "周").replace("礼拜", "周")
    if w in ("周一", "周1"):
        return 1
    if w in ("周二", "周2"):
        return 2
    if w in ("周三", "周3"):
        return 3
    if w in ("周四", "周4"):
        return 4
    if w in ("周五", "周5"):
        return 5
    if w in ("周六", "周6"):
        return 6
    if w in ("周日", "周天", "周7"):
        return 7
    if w.isdigit() and 1 <= int(w) <= 7:
        return int(w)
    return None


# --------------------------------------------------------------------------
# 设计说明（改这里之前先读）
#
# 每个工具拆成三层：
#   1. _xxx_facts(...)  只算数，返回 dict。唯一的数据来源。
#   2. _text_xxx(f)     把 facts 拼成给大模型看的文本。
#   3. _card_xxx(f)     把 facts 映射成给页面渲染的卡片。
#
# 为什么要这么拆：以前只有第 2 层，数字靠模型在回答里复述一遍。
# 模型抄错一个数字，整套系统的可信度就没了；而且复述本身要花输出 token，
# 课表/趋势这类问题答一次就是 700~1000 字。
# 现在数字由前端从 facts 直接渲染，模型只写解读。
#
# 铁律：文本层与卡片层只能读 facts，不许自己再查一遍库。
# 否则两边各查各的，迟早出现「卡片写 2.43、正文写 2.44」。
#
# 改动后必须跑：python snapshot_tools.py diff baseline.json
# 文本是要喂给模型的输入，格式漂移会让模型表现悄悄变化。
# --------------------------------------------------------------------------


# --------------------------------------------------------------------------
# 工具 1：成绩明细
# --------------------------------------------------------------------------

def _scores_facts(student_id: str, course_name: str = "") -> dict:
    sql = """
        SELECT c.course_name AS course_name,
               c.credit      AS credit,
               c.category    AS category,
               sc.term       AS term,
               sc.score      AS score,
               sc.is_retake  AS is_retake,
               sc.is_makeup  AS is_makeup
        FROM scores sc
        JOIN courses c ON c.course_id = sc.course_id
        WHERE sc.student_id = ?
    """
    params: list = [student_id]
    if course_name:
        sql += " AND c.course_name LIKE ?"
        params.append(f"%{course_name}%")
    sql += " ORDER BY sc.term, c.course_name"

    rows = _query(sql, tuple(params))
    if not rows:
        return {"ok": False, "msg": f"没有找到学号 {student_id} 的成绩记录，请确认学号是否正确。"}

    total_credit = sum(r["credit"] for r in rows)
    return {
        "ok": True,
        "course_name": course_name,
        "rows": rows,
        "total_credit": total_credit,
        "weighted": sum(r["credit"] * r["score"] for r in rows) / total_credit,
        "failed": sum(1 for r in rows if r["score"] < 60),
    }


def _text_scores(f: dict) -> str:
    if not f["ok"]:
        return f["msg"]
    lines = []
    for r in f["rows"]:
        flag = "（重修）" if r["is_retake"] else ("（补考）" if r["is_makeup"] else "")
        lines.append(
            f"{r['term']}｜{r['course_name']}（{r['credit']:g} 学分，{r['category'] or '未分类'}）"
            f"：{r['score']:.0f} 分{flag}"
        )
    lines.append(
        f"—— 共 {len(f['rows'])} 条记录 / {f['total_credit']:g} 学分 / "
        f"加权平均 {f['weighted']:.2f} / 不及格 {f['failed']} 门"
    )
    return "\n".join(lines)


def _card_scores(f: dict) -> dict | None:
    if not f["ok"]:
        return None
    rows = f["rows"]
    show = rows[:12]                      # 卡片只放前 12 条，完整清单在正文
    return {
        "kind": "table",
        "title": f"成绩明细 · {f['course_name']}" if f["course_name"] else "成绩明细",
        "columns": ["学期", "课程", "学分", "成绩"],
        "rows": [[r["term"], r["course_name"] + ("（重修）" if r["is_retake"] else ""),
                  f"{r['credit']:g}", f"{r['score']:.0f}"] for r in show],
        "highlight": [i for i, r in enumerate(show) if r["score"] < 60],
        "footer": (f"共 {len(rows)} 条 · {f['total_credit']:g} 学分 · "
                   f"加权 {f['weighted']:.2f} · 不及格 {f['failed']} 门"
                   + (f"（仅显示前 12 条）" if len(rows) > 12 else "")),
    }


def query_scores(student_id: str, course_name: str = "") -> str:
    """查询某个学生的成绩明细，可按课程名模糊匹配；附带加权平均分与绩点。

    Args:
        student_id: 学生学号（10 位数字）
        course_name: 课程名关键词，例如 数据库；留空则返回全部成绩
    """
    return _text_scores(_scores_facts(student_id, course_name))


# --------------------------------------------------------------------------
# 工具 2：绩点与排名
# --------------------------------------------------------------------------

def _gpa_facts(student_id: str, by_term: bool = False) -> dict:
    if by_term:
        rows = _query(
            """
            SELECT sc.term                 AS term,
                   SUM(c.credit)           AS credit,
                   COUNT(*)                AS cnt,
                   SUM(c.credit * sc.score) AS sum_score,
                   SUM(sc.gpa_credit)      AS sum_gpa
            FROM scores sc
            JOIN courses c ON c.course_id = sc.course_id
            WHERE sc.student_id = ?
            GROUP BY sc.term
            ORDER BY sc.term
            """,
            (student_id,),
        )
        if not rows:
            return {"ok": False, "msg": f"没有找到学号 {student_id} 的成绩记录。"}
        cur = current_term()
        return {
            "ok": True,
            "by_term": True,
            "current": cur,
            "terms": [{
                "term": r["term"],
                "weighted": r["sum_score"] / r["credit"],
                "gpa": r["sum_gpa"] / r["credit"],
                "credit": r["credit"],
                "cnt": r["cnt"],
                "is_current": r["term"] == cur,
            } for r in rows],
        }

    row = _query(
        """
        SELECT COUNT(*)                                       AS cnt,
               SUM(c.credit)                                  AS credit,
               SUM(c.credit * sc.score)                       AS sum_score,
               SUM(sc.gpa_credit)                             AS sum_gpa,
               SUM(CASE WHEN sc.score < 60 THEN 1 ELSE 0 END) AS failed
        FROM scores sc
        JOIN courses c ON c.course_id = sc.course_id
        WHERE sc.student_id = ?
        """,
        (student_id,),
    )[0]
    if not row["cnt"]:
        return {"ok": False, "msg": f"没有找到学号 {student_id} 的成绩记录。"}

    rank_row = _query(
        """
        WITH agg AS (
            SELECT sc.student_id AS sid,
                   SUM(c.credit * sc.score) / SUM(c.credit) AS w
            FROM scores sc
            JOIN courses c ON c.course_id = sc.course_id
            GROUP BY sc.student_id
        )
        SELECT
            (SELECT COUNT(*) FROM agg)                          AS total,
            (SELECT COUNT(*) FROM agg WHERE w > (SELECT w FROM agg WHERE sid = ?)) + 1 AS rank
        """,
        (student_id,),
    )[0]

    name_row = _query("SELECT name, class_name FROM students WHERE student_id = ?", (student_id,))
    who = f"{name_row[0]['name']}（{name_row[0]['class_name']}）" if name_row else student_id

    return {
        "ok": True,
        "by_term": False,
        "who": who,
        "name": name_row[0]["name"] if name_row else student_id,
        "class_name": name_row[0]["class_name"] if name_row else "",
        "weighted": row["sum_score"] / row["credit"],
        "gpa": row["sum_gpa"] / row["credit"],
        "credit": row["credit"],
        "courses": row["cnt"],
        "failed": row["failed"],
        "rank": rank_row["rank"],
        "total": rank_row["total"],
    }


def _text_gpa(f: dict) -> str:
    if not f["ok"]:
        return f["msg"]
    if f["by_term"]:
        lines = []
        for r in f["terms"]:
            mark = "  ← 本学期" if r["is_current"] else ""
            lines.append(
                f"{r['term']}：加权 {r['weighted']:.2f}｜"
                f"绩点 {r['gpa']:.4f}"
                f"（{r['credit']:g} 学分 / {r['cnt']} 门）{mark}"
            )
        return "\n".join(lines)
    return (
        f"{f['who']} 累计：加权平均分 {f['weighted']:.2f}｜"
        f"平均学分绩点 {f['gpa']:.4f}｜"
        f"{f['credit']:g} 学分 / {f['courses']} 门课 / 不及格 {f['failed']} 门｜"
        f"班级排名 {f['rank']}/{f['total']}"
    )


def _short_term(term: str) -> str:
    """2023-2024学年第一学期 → 23/24 上。图上标签太长会挤在一起。"""
    try:
        year, rest = term.split("学年", 1)
        a, b = year.split("-")
        half = "上" if "第一" in rest else ("下" if "第二" in rest else "")
        return f"{a[2:]}/{b[2:]} {half}".strip()
    except (ValueError, IndexError):
        return term


def _card_gpa(f: dict) -> dict | None:
    if not f["ok"]:
        return None
    if f["by_term"]:
        return {
            "kind": "trend",
            "title": "各学期成绩趋势",
            "series": [{
                "label": _short_term(r["term"]),
                "value": round(r["gpa"], 4),
                "sub": f"加权 {r['weighted']:.2f} · {r['credit']:g} 学分",
                "current": r["is_current"],
            } for r in f["terms"]],
            "unit": "绩点",
            "scale": 4.0,
        }
    return {
        "kind": "stat",
        "title": f"{f['name']} · 累计学业表现",
        "stats": [
            {"label": "平均学分绩点", "value": f"{f['gpa']:.4f}", "hint": "满绩 4.0"},
            {"label": "加权平均分", "value": f"{f['weighted']:.2f}", "hint": "按学分加权"},
            {"label": "班级排名", "value": f"{f['rank']}", "unit": f"/{f['total']}", "hint": "按加权分"},
            {"label": "已修学分", "value": f"{f['credit']:g}", "unit": "分", "hint": f"{f['courses']} 门课"},
        ],
        "footer": f"不及格 {f['failed']} 门" + ("　·　数据来自教务成绩库" if f["failed"] == 0 else "　·　建议尽快重修"),
    }


def query_gpa_summary(student_id: str, by_term: bool = False) -> str:
    """查询学生的加权平均分、平均学分绩点、班级排名；可按学期分组。

    只返回统计结果，不返回逐门课程，需要明细请用 query_scores。

    Args:
        student_id: 学生学号（10 位数字）
        by_term: True 时按学期分组返回；False 时返回总累计（默认）
    """
    return _text_gpa(_gpa_facts(student_id, by_term))


# --------------------------------------------------------------------------
# 工具 3：班级统计
# --------------------------------------------------------------------------

def _class_facts(student_id: str) -> dict:
    info = _query("SELECT class_name FROM students WHERE student_id = ?", (student_id,))
    if not info:
        return {"ok": False, "msg": f"没有找到学号 {student_id} 的学生。"}

    cls = info[0]["class_name"]
    rows = _query(
        """
        WITH per AS (
            SELECT sc.student_id AS sid,
                   SUM(c.credit * sc.score) / SUM(c.credit) AS w,
                   SUM(CASE WHEN sc.score < 60 THEN 1 ELSE 0 END) AS fail,
                   COUNT(*) AS n
            FROM scores sc
            JOIN courses c   ON c.course_id = sc.course_id
            JOIN students s  ON s.student_id = sc.student_id
            WHERE s.class_name = ?
            GROUP BY sc.student_id
        )
        SELECT COUNT(*) AS total,
               AVG(w)    AS avg_w,
               MAX(w)    AS max_w,
               MIN(w)    AS min_w,
               SUM(fail) * 1.0 / SUM(n) AS fail_rate,
               (SELECT COUNT(*) FROM per WHERE w > (SELECT w FROM per WHERE sid = ?)) + 1 AS my_rank,
               (SELECT w FROM per WHERE sid = ?) AS my_w
        FROM per
        """,
        (cls, student_id, student_id),
    )[0]

    if not rows["total"]:
        return {"ok": False, "msg": f"{cls} 暂时没有成绩数据。"}

    return {"ok": True, "cls": cls, **{k: rows[k] for k in
            ("total", "avg_w", "max_w", "min_w", "fail_rate", "my_rank", "my_w")}}


def _text_class(f: dict) -> str:
    if not f["ok"]:
        return f["msg"]
    return (
        f"{f['cls']}：{f['total']} 人｜平均加权 {f['avg_w']:.2f}｜"
        f"最高 {f['max_w']:.2f}｜最低 {f['min_w']:.2f}｜"
        f"不及格率 {f['fail_rate'] * 100:.2f}%｜"
        f"你的排名 {f['my_rank']}/{f['total']}（加权 {f['my_w']:.2f}）"
    )


def _card_class(f: dict) -> dict | None:
    if not f["ok"]:
        return None
    beat = round((f["total"] - f["my_rank"] + 1) / f["total"] * 100)
    return {
        "kind": "stat",
        "title": f"{f['cls']} · 班级整体",
        "stats": [
            {"label": "你的排名", "value": f"{f['my_rank']}", "unit": f"/{f['total']}", "hint": f"超过 {beat}% 同学"},
            {"label": "你的加权", "value": f"{f['my_w']:.2f}", "hint": "按学分加权"},
            {"label": "班级平均", "value": f"{f['avg_w']:.2f}", "hint": f"最高 {f['max_w']:.2f}"},
            {"label": "不及格率", "value": f"{f['fail_rate'] * 100:.2f}", "unit": "%", "hint": f"班级 {f['total']} 人"},
        ],
    }


def query_class_stats(student_id: str) -> str:
    """查询该学生所在班级的整体情况：人数、平均加权分、最高/最低分、不及格率、本人排名。

    Args:
        student_id: 学生学号（10 位数字），用于定位班级
    """
    return _text_class(_class_facts(student_id))


# --------------------------------------------------------------------------
# 工具 4：课表
# --------------------------------------------------------------------------

def _schedule_facts(student_id: str, term: str = "", weekday: str = "") -> dict:
    t = _norm_term(term)
    rows = _query(
        """
        SELECT * FROM schedule
        WHERE student_id = ? AND term = ?
        ORDER BY weekday, slot
        """,
        (student_id, t),
    )

    if not rows:
        latest = _query(
            "SELECT term FROM schedule WHERE student_id = ? ORDER BY term DESC LIMIT 1",
            (student_id,),
        )
        if not latest:
            return {"ok": False, "msg": f"没有找到学号 {student_id} 的课表数据。"}
        t = latest[0]["term"]
        rows = _query(
            "SELECT * FROM schedule WHERE student_id = ? AND term = ? ORDER BY weekday, slot",
            (student_id, t),
        )

    wd = _norm_weekday(weekday)
    if wd:
        rows = [r for r in rows if r["weekday"] == wd]
        if not rows:
            return {"ok": False, "msg": f"{t} {WEEKDAYS[wd]}没有课。"}

    if not rows:
        return {"ok": False, "msg": f"{t} 没有排课。"}

    return {"ok": True, "term": t, "weekday": wd, "rows": rows}


def _text_schedule(f: dict) -> str:
    if not f["ok"]:
        return f["msg"]
    rows, wd = f["rows"], f["weekday"]
    lines = [f"{f['term']} 课表（共 {len(rows)} 节/周）" if not wd
             else f"{f['term']}｜{WEEKDAYS[wd]} 共 {len(rows)} 节"]
    cur_day = None
    for r in rows:
        if r["weekday"] != cur_day:
            cur_day = r["weekday"]
            lines.append(f"【{WEEKDAYS.get(cur_day, cur_day)}】")
        lines.append(
            f"  第{r['period']}节 {r['start_time']}-{r['end_time']}｜"
            f"{r['course_name']}｜{r['teacher']}｜{r['location']}｜{r['weeks']}"
        )
    return "\n".join(lines)


def _card_schedule(f: dict) -> dict | None:
    if not f["ok"]:
        return None
    days: dict[int, list] = {}
    for r in f["rows"]:
        days.setdefault(r["weekday"], []).append({
            "period": r["period"],
            "time": f"{r['start_time'][:5]}-{r['end_time'][:5]}",
            "course": r["course_name"],
            "teacher": r["teacher"],
            "room": r["location"],
            "weeks": r["weeks"],
        })
    return {
        "kind": "schedule",
        "title": f"{f['term']} 课表",
        "subtitle": f"共 {len(f['rows'])} 节/周",
        "days": [{"day": WEEKDAYS[d], "items": days[d]} for d in sorted(days)],
    }


def query_schedule(student_id: str, term: str = "", weekday: str = "") -> str:
    """查询学生的课表，可按学期、星期筛选。

    Args:
        student_id: 学生学号（10 位数字）
        term: 学期，例如 2025-2026学年第二学期；留空或填「本学期」表示当前学期
        weekday: 星期几，例如 周一；留空返回整周
    """
    return _text_schedule(_schedule_facts(student_id, term, weekday))


# --------------------------------------------------------------------------
# 工具 5：校园服务设施（图书馆 / 食堂 / 校医院 / 快递 …）
# --------------------------------------------------------------------------

def _place_facts(keyword: str = "") -> dict:
    rows = _query("SELECT * FROM campus_places ORDER BY place_id")
    if keyword:
        kw = keyword.strip()
        parts = [p for p in kw.replace("，", " ").replace(",", " ").split() if p]

        def hit_name(r: dict) -> bool:
            blob = f"{r['name']}{r['category']}{r['alias']}"
            return any(p in blob for p in parts) or kw in blob

        def hit_any(r: dict) -> bool:
            blob = " ".join(str(r.get(k) or "") for k in
                            ("name", "category", "alias", "location", "note"))
            return any(p in blob for p in parts) or kw in blob

        # 先按名称/类别匹配；没有命中再退到位置与说明，避免“宿舍”搜出一堆校车
        primary = [r for r in rows if hit_name(r)]
        rows = primary or [r for r in rows if hit_any(r)]
        if not rows:
            names = "、".join(r["name"] for r in _query("SELECT name FROM campus_places"))
            return {"ok": False,
                    "msg": f"没有找到「{keyword}」的相关信息。可以查询这些场所：{names}"}

    return {"ok": True, "keyword": keyword, "rows": rows}


def _text_place(f: dict) -> str:
    if not f["ok"]:
        return f["msg"]
    lines = []
    for r in f["rows"]:
        lines.append(f"【{r['name']}】（{r['category']}）位置：{r['location']}")
        lines.append(f"  开放时间：周一至周五 {r['weekday_hours']}；周末 {r['weekend_hours']}")
        if r["phone"]:
            lines.append(f"  电话：{r['phone']}")
        if r["note"]:
            lines.append(f"  说明：{r['note']}")
    return "\n".join(lines)


def _card_place(f: dict) -> dict | None:
    if not f["ok"]:
        return None
    return {
        "kind": "places",
        "title": f"校园场所 · {f['keyword']}" if f["keyword"] else "校园场所一览",
        "items": [{
            "name": r["name"],
            "category": r["category"],
            "location": r["location"],
            "hours": f"周一至周五 {r['weekday_hours']}　周末 {r['weekend_hours']}",
            "phone": r["phone"] or "",
            "note": r["note"] or "",
        } for r in f["rows"][:6]],
    }


def query_campus_place(keyword: str = "") -> str:
    """查询校园场所的开放时间、位置、电话，例如图书馆、食堂、体育馆、校医院、快递站。

    Args:
        keyword: 场所名称或类别关键词，例如 图书馆、食堂、医院；留空则列出全部场所
    """
    return _text_place(_place_facts(keyword))


# --------------------------------------------------------------------------
# 工具 6：校历与重要时间节点
# --------------------------------------------------------------------------

def _calendar_facts(keyword: str = "") -> dict:
    rows = _query("SELECT * FROM academic_calendar ORDER BY start_date")
    if keyword:
        kw = keyword.strip()
        rows = [r for r in rows if kw in f"{r['event']}{r['note']}{r['term']}"]
        if not rows:
            return {"ok": False, "msg": f"校历里没有找到与「{keyword}」相关的安排。"}
    return {"ok": True, "keyword": keyword, "rows": rows}


def _text_calendar(f: dict) -> str:
    if not f["ok"]:
        return f["msg"]
    lines = []
    for r in f["rows"]:
        span = r["start_date"] if r["start_date"] == r["end_date"] else f"{r['start_date']} 至 {r['end_date']}"
        note = f"（{r['note']}）" if r["note"] else ""
        lines.append(f"{span}｜{r['event']}{note}")
    return "\n".join(lines)


def _card_calendar(f: dict) -> dict | None:
    if not f["ok"]:
        return None
    return {
        "kind": "timeline",
        "title": f"校历 · {f['keyword']}" if f["keyword"] else "本学年校历",
        "items": [{
            "date": r["start_date"] if r["start_date"] == r["end_date"]
                    else f"{r['start_date']} → {r['end_date']}",
            "event": r["event"],
            "note": r["note"] or "",
        } for r in f["rows"][:10]],
    }


def query_calendar(keyword: str = "") -> str:
    """查询校历安排：开学、期中、考试周、寒暑假、节假日等时间节点。

    Args:
        keyword: 关键词，例如 考试、寒假、开学；留空返回整个学年
    """
    return _text_calendar(_calendar_facts(keyword))


# --------------------------------------------------------------------------
# 供 Agent 使用的工具清单（OpenAI function calling 格式）
# --------------------------------------------------------------------------

def _spec(name: str, desc: str, props: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {
                "type": "object",
                "properties": props,
                "required": required,
            },
        },
    }


TOOL_SPECS = [
    _spec(
        "query_scores",
        "查询某个学生的逐门成绩明细（课程、学分、学期、分数、重修标记），"
        "并给出该范围内的加权平均分。问「某门课考了多少分」「成绩单」时用这个。",
        {
            "student_id": {"type": "string", "description": "学生学号（10 位数字）"},
            "course_name": {"type": "string", "description": "课程名关键词，可留空表示全部"},
        },
        ["student_id"],
    ),
    _spec(
        "query_gpa_summary",
        "查询学生的加权平均分、平均学分绩点、班级排名，可按学期分组。"
        "问「绩点多少」「排名第几」「每学期成绩趋势」时用这个，不要用 query_scores 自己算。",
        {
            "student_id": {"type": "string", "description": "学生学号（10 位数字）"},
            "by_term": {"type": "boolean", "description": "true 按学期分组，false 只返回累计"},
        },
        ["student_id"],
    ),
    _spec(
        "query_class_stats",
        "查询学生所在班级的整体情况：班级人数、平均加权分、最高/最低分、不及格率，"
        "以及本人在班里的排名。问「班上有多少人」「班级平均分」「我排第几」时用这个。",
        {
            "student_id": {"type": "string", "description": "学生学号（10 位数字）"},
        },
        ["student_id"],
    ),
    _spec(
        "query_schedule",
        "查询学生课表：周几、第几节、什么课、哪个老师、哪间教室。"
        "问「课表」「明天有什么课」「这学期有哪些课」时用这个。",
        {
            "student_id": {"type": "string", "description": "学生学号（10 位数字）"},
            "term": {"type": "string", "description": "学期；留空表示本学期"},
            "weekday": {"type": "string", "description": "星期几，例如 周一；留空表示整周"},
        },
        ["student_id"],
    ),
    _spec(
        "query_campus_place",
        "查询校园场所的开放时间、位置和电话：图书馆、食堂、体育馆、校医院、"
        "快递站、浴室、超市、校园卡中心、校车等。问「几点开门/关门」「在哪里」时用这个。",
        {
            "keyword": {"type": "string", "description": "场所名称或类别，例如 图书馆、食堂、医院"},
        },
        [],
    ),
    _spec(
        "query_calendar",
        "查询校历：开学时间、期中检查、期末考试周、寒暑假、法定节假日安排。",
        {
            "keyword": {"type": "string", "description": "关键词，例如 考试、寒假、开学；可留空"},
        },
        [],
    ),
]

TOOL_MAP = {
    "query_scores": query_scores,
    "query_gpa_summary": query_gpa_summary,
    "query_class_stats": query_class_stats,
    "query_schedule": query_schedule,
    "query_campus_place": query_campus_place,
    "query_calendar": query_calendar,
}

# 参数里有 student_id 的工具，调用时统一补上当前登录学生，避免模型猜学号
NEEDS_STUDENT = {
    name for name in TOOL_MAP
    if "student_id" in json.dumps(
        next(s for s in TOOL_SPECS if s["function"]["name"] == name)
    )
}


# 三个视图，都只读 facts：算数 / 给模型看 / 给页面看
FACTS_MAP = {
    "query_scores": _scores_facts,
    "query_gpa_summary": _gpa_facts,
    "query_class_stats": _class_facts,
    "query_schedule": _schedule_facts,
    "query_campus_place": _place_facts,
    "query_calendar": _calendar_facts,
}

TEXT_MAP = {
    "query_scores": _text_scores,
    "query_gpa_summary": _text_gpa,
    "query_class_stats": _text_class,
    "query_schedule": _text_schedule,
    "query_campus_place": _text_place,
    "query_calendar": _text_calendar,
}

CARD_MAP = {
    "query_scores": _card_scores,
    "query_gpa_summary": _card_gpa,
    "query_class_stats": _card_class,
    "query_schedule": _card_schedule,
    "query_campus_place": _card_place,
    "query_calendar": _card_calendar,
}


def call_tool_ex(name: str, args: dict,
                 student_id: str | None = None) -> tuple[str, dict | None]:
    """调用工具，返回（给模型看的文本, 给页面渲染的卡片）。

    只算一次 facts，文本与卡片都由它派生，所以两边数字不可能打架。
    卡片是可选装饰：算卡片失败绝不能让整个查询失败，否则等于用一个展示层
    把数据层拖死。
    """
    facts_fn = FACTS_MAP.get(name)
    if facts_fn is None:
        return f"没有名为 {name} 的工具。可用工具：{'、'.join(TOOL_MAP)}", None

    args = dict(args or {})
    if student_id and name in NEEDS_STUDENT:
        args["student_id"] = student_id          # 身份由系统注入，不信任模型填的值
    try:
        facts = facts_fn(**args)
    except TypeError as exc:
        return f"参数不正确：{exc}", None
    except Exception as exc:                     # noqa: BLE001
        return f"查询失败：{type(exc).__name__}: {exc}", None

    text = TEXT_MAP[name](facts)
    card = None
    if facts.get("ok"):
        try:
            card = CARD_MAP[name](facts)
        except Exception as exc:                 # noqa: BLE001
            print(f"[card] {name} 生成卡片失败（不影响回答）：{exc}", flush=True)
    return text, card


def call_tool(name: str, args: dict, student_id: str | None = None) -> str:
    """只要文本的旧接口，MCP 服务端与快照脚本仍走这里。"""
    return call_tool_ex(name, args, student_id)[0]


# --------------------------------------------------------------------------
# 页面用的学生概览
# --------------------------------------------------------------------------

def student_profile(student_id: str) -> dict:
    """返回首页卡片需要的信息：姓名、班级、本学期课程数、累计绩点、排名。"""
    info = _query(
        "SELECT student_id, name, class_name, major FROM students WHERE student_id = ?",
        (student_id,),
    )
    if not info:
        return {"student_id": student_id, "name": "未知学生", "class_name": "-",
                "major": "-", "term": current_term(), "gpa": None, "credits": 0,
                "courses": 0, "rank": "-"}

    base = info[0]
    agg = _query(
        """
        SELECT COUNT(*) AS cnt, SUM(c.credit) AS credit,
               SUM(sc.gpa_credit) / SUM(c.credit) AS gpa
        FROM scores sc JOIN courses c ON c.course_id = sc.course_id
        WHERE sc.student_id = ?
        """,
        (student_id,),
    )[0]
    rank = _query(
        """
        WITH agg AS (
            SELECT sc.student_id AS sid, SUM(c.credit * sc.score) / SUM(c.credit) AS w
            FROM scores sc JOIN courses c ON c.course_id = sc.course_id
            GROUP BY sc.student_id
        )
        SELECT (SELECT COUNT(*) FROM agg) AS total,
               (SELECT COUNT(*) FROM agg WHERE w > (SELECT w FROM agg WHERE sid = ?)) + 1 AS rank
        """,
        (student_id,),
    )[0]
    term = current_term()
    courses = _query(
        "SELECT COUNT(DISTINCT course_name) AS n FROM schedule WHERE student_id = ? AND term = ?",
        (student_id, term),
    )[0]["n"]

    base.update({
        "term": term,
        "gpa": round(agg["gpa"], 4) if agg["gpa"] else None,
        "credits": agg["credit"] or 0,
        "courses": agg["cnt"] or 0,
        "term_courses": courses,
        "rank": f"{rank['rank']}/{rank['total']}" if rank["total"] else "-",
    })
    return base
