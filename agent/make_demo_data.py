"""生成一份合成演示数据，让仓库在没有真实名单的情况下也能跑通。

为什么要有这个脚本：仓库里的 data/raw 是真实的同学姓名、学号和成绩，
按隐私要求不入库。别人 clone 下来想跑通全链路，用这个脚本造一份即可。

用法：
    python make_demo_data.py          # 生成 data/raw/{students,scores}.csv
    python init_db.py                 # 建表并灌入
    python build_campus_extras.py     # 补课表、场所、校历

固定随机种子，每次生成的数据完全一致——排查问题时不希望数据每次都不一样。
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

BASE = Path(__file__).resolve().parent
RAW = BASE / "data" / "raw"
SEED = 20270301
CLASSES = [
    ("计算机231班", "计算机科学与技术"),
    ("软件231班", "软件工程"),
    ("网络231班", "网络工程"),
]
TERMS = [
    "2023-2024学年第一学期", "2023-2024学年第二学期",
    "2024-2025学年第一学期", "2024-2025学年第二学期",
    "2025-2026学年第一学期", "2025-2026学年第二学期",
    "2026-2027学年第一学期",
]
COURSES = [
    ("高等数学（一）", 4.5, "学科基础"), ("高等数学（二）", 5.5, "学科基础"),
    ("线性代数", 2.0, "学科基础"), ("概率统计", 3.0, "学科基础"),
    ("大学物理（一）", 3.0, "学科基础"), ("大学英语（一）", 3.0, "通识"),
    ("大学英语（二）", 6.0, "通识"), ("C语言程序设计", 4.0, "专业核心"),
    ("数据结构与算法设计", 5.0, "专业核心"), ("计算机组成原理", 3.0, "专业核心"),
    ("操作系统", 2.0, "专业核心"), ("计算机网络", 3.5, "专业核心"),
    ("数据库原理与技术", 3.5, "专业核心"), ("面向对象程序设计", 3.5, "专业核心"),
    ("Java程序设计", 3.5, "专业核心"), ("Python程序设计", 4.0, "专业核心"),
    ("离散数学", 3.0, "学科基础"), ("数字电路与逻辑设计", 3.5, "专业核心"),
    ("马克思主义基本原理", 3.0, "通识"), ("大学生心理健康教育", 2.0, "通识"),
    ("体育（一）", 1.0, "通识"), ("体育（二）", 1.0, "通识"),
    ("移动应用开发", 4.0, "专业选修"), ("云计算基础", 2.0, "专业选修"),
    ("Web数据库程序设计", 3.0, "专业选修"), ("软件工程导论", 3.0, "专业核心"),
    ("编译原理", 3.0, "专业核心"), ("人工智能导论", 3.0, "专业选修"),
    ("机器学习基础", 3.0, "专业选修"), ("大数据技术基础", 3.0, "专业选修"),
    ("信息安全导论", 2.5, "专业选修"), ("物联网技术", 2.5, "专业选修"),
    ("嵌入式系统", 3.0, "专业选修"), ("数字图像处理", 3.0, "专业选修"),
    ("计算机图形学", 3.0, "专业选修"), ("人机交互", 2.0, "专业选修"),
    ("软件测试", 2.5, "专业核心"), ("项目管理", 2.0, "专业选修"),
    ("电子商务概论", 2.0, "通识"), ("形势与政策", 2.0, "通识"),
    ("军事理论", 2.0, "通识"), ("大学生职业发展规划", 1.0, "通识"),
]


def main() -> None:
    rng = random.Random(SEED)
    RAW.mkdir(parents=True, exist_ok=True)

    students = []
    for i in range(1, 51):
        cls, major = CLASSES[i % len(CLASSES)]
        students.append({
            "student_id": f"2027030{i:03d}",
            "name": f"演示学生{i:02d}",
            "class_name": cls,
            "major": major,
            "graduation": "2027年6月",
        })

    scores = []
    per_term = len(COURSES) // len(TERMS)          # 42 门课 / 7 学期 = 每学期 6 门
    for stu in students:
        # 每个学生一份打乱后的课程计划，顺序切分到各学期：
        # 同一门课不会在多个学期反复出现（除非刻意造重修），否则一眼假
        plan = COURSES[:]
        rng.shuffle(plan)
        for ti, term in enumerate(TERMS):
            picked = plan[ti * per_term:(ti + 1) * per_term]
            term_scores = []
            for name, credit, category in picked:
                score = round(min(100, max(45, rng.gauss(78, 9))), 1)
                # 绩点按 (分数-50)/10 折算，与工具的 GPA 口径一致
                gpa = max(0.0, (score - 50) / 10)
                term_scores.append(score)
                scores.append({
                    "student_id": stu["student_id"],
                    "course_name": name,
                    "credit": credit,
                    "category": category,
                    "term": term,
                    "score": score,
                    "gpa_credit": round(gpa * credit, 2),
                    "is_retake": 1 if score < 60 and rng.random() < 0.6 else 0,
                    "is_makeup": 1 if score < 60 and rng.random() < 0.4 else 0,
                    "term_avg": 0,  # 下面统一回填
                })
            avg = round(sum(term_scores) / len(term_scores), 2)
            for row in scores[-len(picked):]:
                row["term_avg"] = avg

    with open(RAW / "students.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["student_id", "name", "class_name", "major", "graduation"])
        w.writeheader()
        w.writerows(students)

    with open(RAW / "scores.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["student_id", "course_name", "credit", "category",
                                          "term", "score", "gpa_credit", "is_retake",
                                          "is_makeup", "term_avg"])
        w.writeheader()
        w.writerows(scores)

    print(f"已生成 {len(students)} 名学生、{len(scores)} 条成绩 -> {RAW}")
    print("下一步：python init_db.py && python build_campus_extras.py")


if __name__ == "__main__":
    main()
