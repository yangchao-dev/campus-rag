import csv
import sqlite3
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
SRC = BASE / "data" / "raw"
DB = BASE / "data" / "campus.db"

conn = sqlite3.connect(DB)
cur = conn.cursor()
cur.execute("PRAGMA foreign_keys = ON")

cur.executescript("""
DROP TABLE IF EXISTS scores;
DROP TABLE IF EXISTS courses;
DROP TABLE IF EXISTS students;

CREATE TABLE students (
  student_id TEXT PRIMARY KEY,
  name       TEXT NOT NULL,
  class_name TEXT,
  major      TEXT,
  graduation TEXT
);

CREATE TABLE courses (
  course_id   INTEGER PRIMARY KEY AUTOINCREMENT,
  course_name TEXT NOT NULL,
  credit      REAL NOT NULL,
  category    TEXT,
  UNIQUE (course_name, credit)
);

CREATE TABLE scores (
  score_id   INTEGER PRIMARY KEY AUTOINCREMENT,
  student_id TEXT NOT NULL REFERENCES students (student_id),
  course_id  INTEGER NOT NULL REFERENCES courses (course_id),
  term       TEXT NOT NULL,
  score      REAL,
  gpa_credit REAL,
  is_retake  INTEGER DEFAULT 0,
  is_makeup  INTEGER DEFAULT 0,
  term_avg   REAL,
  UNIQUE (student_id, course_id, term)
);
""")

with open(SRC / "students.csv", encoding="utf-8-sig") as f:
    student_rows = list(csv.DictReader(f))

cur.executemany(
    "INSERT INTO students (student_id, name, class_name, major, graduation) "
    "VALUES (?, ?, ?, ?, ?)",
    [
        (
            r["student_id"],
            r["name"],
            r["class_name"],
            r["major"],
            r["graduation"],
        )
        for r in student_rows
    ],
)

with open(SRC / "scores.csv", encoding="utf-8-sig") as f:
    score_rows = list(csv.DictReader(f))

course_id_map = {}
for r in score_rows:
    key = (r["course_name"], float(r["credit"]))
    if key not in course_id_map:
        cur.execute(
            "INSERT INTO courses (course_name, credit, category) VALUES (?, ?, ?)",
            (r["course_name"], float(r["credit"]), r["category"]),
        )
        course_id_map[key] = cur.lastrowid

cur.executemany(
    "INSERT INTO scores (student_id, course_id, term, score, gpa_credit, "
    "is_retake, is_makeup, term_avg) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
    [
        (
            r["student_id"],
            course_id_map[(r["course_name"], float(r["credit"]))],
            r["term"],
            float(r["score"]),
            float(r["gpa_credit"]),
            int(r["is_retake"]),
            int(r["is_makeup"]),
            float(r["term_avg"]),
        )
        for r in score_rows
    ],
)

conn.commit()

print(f"数据源: {SRC}")
print(f"数据库: {DB}")
print("students:", cur.execute("SELECT COUNT(*) FROM students").fetchone()[0])
print("courses :", cur.execute("SELECT COUNT(*) FROM courses").fetchone()[0])
print("scores  :", cur.execute("SELECT COUNT(*) FROM scores").fetchone()[0])

row = cur.execute(
    """
    SELECT s.student_id, s.name, COUNT(*), SUM(c.credit),
           ROUND(SUM(c.credit * sc.score) / SUM(c.credit), 2)
    FROM scores sc
    JOIN students s ON s.student_id = sc.student_id
    JOIN courses  c ON c.course_id  = sc.course_id
    GROUP BY s.student_id
    ORDER BY s.student_id
    LIMIT 1
    """
).fetchone()
if row:
    print(f"样例学生: {row[1]}（{row[0]}）/ {row[2]} 门 / {row[3]} 学分 / 加权 {row[4]}")

conn.close()
