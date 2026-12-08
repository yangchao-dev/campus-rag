import sqlite3, pathlib

pathlib.Path("data").mkdir(exist_ok=True)
conn = sqlite3.connect("data/campus.db")
cur = conn.cursor()

cur.executescript("""
DROP TABLE IF EXISTS courses;
CREATE TABLE courses (
  student_id TEXT, course_name TEXT, teacher TEXT,
  weekday TEXT, start_time TEXT, end_time TEXT, location TEXT
);
DROP TABLE IF EXISTS scores;
CREATE TABLE scores (
  student_id TEXT, course_name TEXT, credit REAL, score REAL, term TEXT
);
""")

courses = [
    ("2022001", "数据库原理", "王老师", "周一", "08:00", "09:40", "一教305"),
    ("2022001", "操作系统", "李老师", "周二", "10:00", "11:40", "二教208"),
    ("2022001", "软件工程", "张老师", "周三", "14:00", "15:40", "一教101"),
    ("2022001", "计算机网络", "陈老师", "周四", "08:00", "09:40", "三教402"),
]
scores = [
    ("2022001", "数据库原理", 3.0, 88.0, "2025-2026-1"),
    ("2022001", "操作系统", 3.5, 76.0, "2025-2026-1"),
    ("2022001", "软件工程", 2.5, 92.0, "2025-2026-1"),
    ("2022001", "计算机网络", 3.0, 81.0, "2025-2026-1"),
]
cur.executemany("INSERT INTO courses VALUES (?,?,?,?,?,?,?)", courses)
cur.executemany("INSERT INTO scores VALUES (?,?,?,?,?)", scores)
conn.commit()
print("已写入", cur.execute("SELECT COUNT(*) FROM courses").fetchone()[0], "条课表")
