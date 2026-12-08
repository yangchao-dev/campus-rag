"""MCP 服务端：把 campus_tools 里的查询能力暴露成 MCP 工具。

工具实现只有一份，在 campus_tools.py；这里只是薄封装。
统一 Web 服务（unified_app.py）直接 import 同一份实现，
所以 MCP 和 Web 两个入口永远返回一致的数据。
"""

from fastmcp import FastMCP

import campus_tools as T

mcp = FastMCP("campus-tools")


@mcp.tool
def query_scores(student_id: str, course_name: str = "") -> str:
    """查询某个学生的逐门成绩明细，可按课程名模糊匹配，并给出加权平均分。

    Args:
        student_id: 学生学号（10 位数字）
        course_name: 课程名关键词，例如 数据库；留空则返回全部
    """
    return T.query_scores(student_id, course_name)


@mcp.tool
def query_gpa_summary(student_id: str, by_term: bool = False) -> str:
    """查询学生的加权平均分、平均学分绩点与班级排名，可按学期分组。

    Args:
        student_id: 学生学号（10 位数字）
        by_term: True 时按学期分组返回；False 时只返回总累计（默认）
    """
    return T.query_gpa_summary(student_id, by_term)


@mcp.tool
def query_class_stats(student_id: str) -> str:
    """查询学生所在班级的整体情况：人数、平均加权分、最高/最低分、不及格率、本人排名。

    Args:
        student_id: 学生学号（10 位数字）
    """
    return T.query_class_stats(student_id)


@mcp.tool
def query_schedule(student_id: str, term: str = "", weekday: str = "") -> str:
    """查询学生课表：周几、第几节、什么课、哪个老师、哪间教室。

    Args:
        student_id: 学生学号（10 位数字）
        term: 学期，例如 2025-2026学年第二学期；留空表示本学期
        weekday: 星期几，例如 周一；留空返回整周
    """
    return T.query_schedule(student_id, term, weekday)


@mcp.tool
def query_campus_place(keyword: str = "") -> str:
    """查询校园场所的开放时间、位置和电话，例如图书馆、食堂、校医院、快递站。

    Args:
        keyword: 场所名称或类别关键词；留空列出全部
    """
    return T.query_campus_place(keyword)


@mcp.tool
def query_calendar(keyword: str = "") -> str:
    """查询校历：开学、期中检查、考试周、寒暑假等时间节点。

    Args:
        keyword: 关键词，例如 考试、寒假、开学；可留空
    """
    return T.query_calendar(keyword)


if __name__ == "__main__":
    mcp.run()
