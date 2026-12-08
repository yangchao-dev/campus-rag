"""给 6 个工具的输出拍快照，用于「重构前后文本必须逐字一致」的回归对比。

为什么需要它：把工具拆成 facts + formatter 时，文本是喂给大模型的输入，
格式一旦漂移，模型表现就会跟着变，而这种变化极难察觉。所以先用快照钉住。

用法：
    python snapshot_tools.py save baseline.json     # 改代码前
    python snapshot_tools.py diff baseline.json     # 改代码后
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import campus_tools as T

SID = "3125160144"

CASES = [
    ("query_gpa_summary", {"student_id": SID}),
    ("query_gpa_summary", {"student_id": SID, "by_term": True}),
    ("query_class_stats", {"student_id": SID}),
    ("query_scores", {"student_id": SID, "course_name": "数据库"}),
    ("query_scores", {"student_id": SID, "course_name": "高等数学"}),
    ("query_scores", {"student_id": SID, "course_name": "不存在的课"}),
    ("query_schedule", {"student_id": SID, "term": "本学期"}),
    ("query_schedule", {"student_id": SID, "term": "本学期", "weekday": "周一"}),
    ("query_schedule", {"student_id": SID, "term": "2023-2024学年第一学期"}),
    ("query_campus_place", {"keyword": "图书馆"}),
    ("query_campus_place", {"keyword": "食堂"}),
    ("query_campus_place", {"keyword": "宿舍"}),
    ("query_calendar", {"keyword": "考试"}),
    ("query_calendar", {"keyword": ""}),
]


def collect() -> dict[str, str]:
    out: dict[str, str] = {}
    for name, args in CASES:
        key = name + "|" + json.dumps(args, ensure_ascii=False, sort_keys=True)
        out[key] = T.call_tool(name, args, SID)
    return out


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "save"
    path = Path(sys.argv[2] if len(sys.argv) > 2 else "baseline.json")
    now = collect()

    if mode == "save":
        path.write_text(json.dumps(now, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"已保存 {len(now)} 条快照 -> {path}")
        return

    old = json.loads(path.read_text(encoding="utf-8"))
    bad = 0
    for key, text in now.items():
        if key not in old:
            print(f"[新增用例] {key}")
            continue
        if old[key] != text:
            bad += 1
            print(f"[文本变了] {key}")
            print(f"   旧：{old[key][:160]}")
            print(f"   新：{text[:160]}")
    print(f"\n对比 {len(old)} 条：一致 {len(old) - bad}，不一致 {bad}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
