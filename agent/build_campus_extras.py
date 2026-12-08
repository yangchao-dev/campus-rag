"""生成校园扩展数据：课表、校园场所、校历。

为什么要有这个脚本：
1. 成绩单里只有分数，没有课表。教务系统进不去，只能按成绩单的课程反推课表。
2. 图书馆/食堂几点开门这类信息，规章库里没有，需要一张结构化表，否则模型只能瞎猜。

生成规则（可复现，按 学号+学期 做随机种子）：
- 每学期 12~15 节/周，每节 2 小节课；
- 优先使用该学期成绩单里真实存在的课程，每门 1 节，学分高的补第 2 节；
- 课程数不足 6 门时，补齐公共课/在修课，保证课表看起来像真的；
- 同一门课在同一学期不会排在一天两次，每天不超过 3 节。

运行：python build_campus_extras.py
"""

from __future__ import annotations

import random
import sqlite3
import zlib
from pathlib import Path

BASE = Path(__file__).resolve().parent
DB = BASE / "data" / "campus.db"

TEACHERS = [
    "李文博", "陈慧敏", "张国强", "王丽娟", "刘志远", "赵雅琴", "周建平",
    "吴晓东", "郑海燕", "孙立新", "马文静", "朱建华", "胡明辉", "林小雨",
    "何俊杰", "高秀兰", "罗志刚", "梁文倩", "宋建波", "唐美玲", "许志强",
    "邓丽华", "冯建国", "曹雨欣",
]

BUILDINGS = ["一教", "二教", "三教", "四教", "实验楼", "工科楼"]

SLOTS = [
    (1, "1-2", "08:00", "09:40"),
    (2, "3-4", "10:00", "11:40"),
    (3, "5-6", "14:00", "15:40"),
    (4, "7-8", "16:00", "17:40"),
    (5, "9-10", "19:00", "20:40"),
]

# 公共课补位池（低年级缺课时的合理填充）
PUBLIC_POOL = [
    "大学英语（三）", "大学体育（三）", "毛泽东思想和中国特色社会主义理论体系概论",
    "习近平新时代中国特色社会主义思想概论", "大学生职业发展与就业指导",
    "军事理论", "大学生心理健康教育", "形势与政策（三）",
]

# 高年级在修课程池（当前学期只有 1 门成绩时用）
CURRENT_POOL = [
    "毕业设计（一）", "专业实习", "就业指导", "创新创业实践",
    "学科前沿讲座", "工程伦理",
]

PLACES = [
    ("图书馆", "学习", "图文信息中心 图书馆", "中心区正门东侧",
     "08:00-22:00", "09:00-21:00", "0797-8312001",
     "凭校园卡入馆；本科生可借 20 册，借期 60 天；考试周延长至 23:00"),
    ("第一食堂", "餐饮", "一食堂 学生餐厅", "学生生活区北侧",
     "06:30-09:00 11:00-13:30 17:00-19:30", "07:00-09:00 11:00-13:30 17:00-19:30",
     "0797-8312011", "一楼大众窗口，二楼风味档口，支持校园卡与微信支付"),
    ("第二食堂", "餐饮", "二食堂 风味餐厅", "学生生活区南侧",
     "06:30-09:00 11:00-13:30 17:00-20:00", "07:00-09:00 11:00-13:30 17:00-20:00",
     "0797-8312012", "以面食、砂锅、麻辣香锅为主，晚间营业到 20:00"),
    ("清真食堂", "餐饮", "民族餐厅", "第二食堂东侧",
     "07:00-09:00 11:00-13:30 17:00-19:30", "07:30-09:00 11:00-13:30 17:00-19:30",
     "0797-8312013", "提供清真餐饮，需持校园卡消费"),
    ("体育馆", "运动", "风雨体育馆", "体育运动区",
     "09:00-21:30", "09:00-21:30", "0797-8312021",
     "羽毛球/篮球场地需在「校园体育」小程序预约，学生凭卡免费 2 小时/天"),
    ("田径场", "运动", "标准田径场", "体育运动区南侧",
     "06:00-22:30", "06:00-22:30", "", "夜间 18:30 后开灯，雨天关闭"),
    ("校医院", "医疗", "校医院 门诊部", "生活区西侧独立小楼",
     "08:00-12:00 14:30-17:30", "08:30-11:30 15:00-17:00", "0797-8312031",
     "急诊 24 小时值班，电话 0797-8312030；医保报销在二楼办理"),
    ("快递驿站", "生活", "菜鸟驿站 校园站", "学生公寓 6 栋一层",
     "09:00-20:00", "09:00-18:00", "0797-8312041",
     "取件需出示取件码；大件包裹在 7 栋后侧仓库领取"),
    ("打印复印店", "生活", "文印中心", "图书馆一层西侧",
     "08:30-21:00", "09:00-18:00", "0797-8312042",
     "A4 黑白 0.1 元/页，彩色 1 元/页；论文装订 8 元/本"),
    ("校园卡服务中心", "事务", "一卡通中心", "行政楼 1 楼 105",
     "09:00-17:00", "休息", "0797-8312051",
     "办理补卡、充值、密码重置；补卡工本费 20 元，需带身份证"),
    ("学生公寓（1-8 栋）", "住宿", "宿舍楼 寝室", "学生生活区",
     "门禁 06:00-23:30", "门禁 06:00-23:30", "0797-8312091",
     "晚归需在宿管处登记；每栋一层设值班室 24 小时有人；报修在「校园服务」小程序提交"),
    ("公共浴室", "生活", "学生浴室", "学生公寓 3 栋东侧",
     "16:00-22:30", "16:00-22:30", "", "刷卡计费，约 0.2 元/分钟；周一上午检修"),
    ("校园超市", "生活", "教育超市", "学生生活区中段",
     "07:30-23:00", "08:00-23:00", "0797-8312061", "支持校园卡、微信、支付宝"),
    ("校车", "交通", "校园班车", "校门口 / 各宿舍区站点",
     "07:00-22:00 每 20 分钟一班", "08:00-21:00 每 30 分钟一班", "",
     "校内免费；往返新老校区班车在行政楼前乘车，需刷校园卡"),
    ("心理咨询中心", "服务", "大学生心理健康教育中心", "大学生活动中心 3 楼",
     "08:30-17:30", "预约制", "0797-8312071",
     "需提前在「心晴」公众号预约，每次 50 分钟，全程保密"),
    ("就业指导中心", "服务", "招生就业处", "行政楼 2 楼",
     "08:30-17:30", "休息", "0797-8312081",
     "三方协议盖章、就业推荐表办理；周三下午专场招聘会"),
    ("保卫处", "安全", "保卫处 警务室", "校门内侧东侧",
     "24 小时", "24 小时", "0797-8312110",
     "报警电话 0797-8312110；失物招领在警务室登记"),
    ("教务处", "事务", "教务处 学籍科", "行政楼 2 楼 201-205",
     "08:30-12:00 14:30-17:30", "休息", "0797-8312201",
     "负责学籍、成绩、选课、考试、重修与毕业审核；教务系统在校园网首页「教务管理」入口"),
    ("学生工作处", "事务", "学生工作部（处）", "行政楼 3 楼 301",
     "08:30-12:00 14:30-17:30", "休息", "0797-8312211",
     "负责奖学金、助学贷款、勤工助学、违纪处分、宿舍调配"),
    ("财务处", "事务", "财务处 收费科", "行政楼 1 楼 102",
     "08:30-12:00 14:30-17:30", "休息", "0797-8312221",
     "学费住宿费缴纳与退费、助学贷款到账查询、报销业务"),
]

CALENDAR = [
    ("2026-2027学年第一学期", "老生报到注册", "2026-08-31", "2026-08-31", "带学生证到学院办公室注册"),
    ("2026-2027学年第一学期", "正式上课", "2026-09-01", "2026-09-01", "第一教学周开始"),
    ("2026-2027学年第一学期", "中秋节放假", "2026-09-25", "2026-09-27", "共 3 天，不调休"),
    ("2026-2027学年第一学期", "国庆节放假", "2026-10-01", "2026-10-07", "共 7 天，9 月 28 日、10 月 11 日调休上课"),
    ("2026-2027学年第一学期", "期中教学检查", "2026-11-09", "2026-11-13", "第 11 教学周"),
    ("2026-2027学年第一学期", "期末考试周", "2027-01-04", "2027-01-15", "具体安排见教务系统考试查询"),
    ("2026-2027学年第一学期", "寒假开始", "2027-01-18", "2027-02-26", "共 6 周"),
    ("2026-2027学年第二学期", "报到注册", "2027-02-27", "2027-02-28", "逾期未注册按学籍管理规定处理"),
    ("2026-2027学年第二学期", "正式上课", "2027-03-01", "2027-03-01", "第二学期第一教学周"),
    ("2026-2027学年第二学期", "清明节放假", "2027-04-05", "2027-04-05", "共 1 天"),
    ("2026-2027学年第二学期", "劳动节放假", "2027-05-01", "2027-05-05", "共 5 天"),
    ("2026-2027学年第二学期", "期末考试周", "2027-06-28", "2027-07-09", "第 18-19 教学周"),
    ("2026-2027学年第二学期", "暑假开始", "2027-07-12", "2027-08-29", "共 7 周"),
]


def teacher_of(course: str) -> str:
    """同一门课固定同一个老师，跨学期也一致，避免自相矛盾。"""
    idx = zlib.crc32(course.encode("utf-8")) % len(TEACHERS)
    return TEACHERS[idx]


def room_of(key: str) -> str:
    """同一门课固定一间教室，两次课不会跑到不同楼上。"""
    rng = random.Random(zlib.crc32(key.encode("utf-8")) & 0xFFFFFFFF)
    return f"{rng.choice(BUILDINGS)}{rng.choice([1, 2, 3, 4, 5])}{rng.randint(1, 12):02d}"


def _base_name(name: str) -> str:
    for suffix in ("（一）", "（二）", "（三）", "（四）", "（五）"):
        name = name.replace(suffix, "")
    return name.strip()


def make_term_courses(rows: list[tuple[str, float]], is_current: bool) -> list[dict]:
    """该学期的课程清单；不足 6 门时用公共课/在修课补齐。"""
    courses = [{"name": n, "credit": c} for n, c in rows]
    existing = {_base_name(c["name"]) for c in courses}
    pool = CURRENT_POOL if is_current else PUBLIC_POOL

    for name in pool:
        if len(courses) >= 6:
            break
        if _base_name(name) in existing:
            continue
        courses.append({"name": name, "credit": 2.0})
        existing.add(_base_name(name))
    return courses


def make_sessions(courses: list[dict], rng: random.Random) -> list[dict]:
    """决定一周上哪些节次：每门 1 节，学分高的补第 2 节，总数 12~15。"""
    target = rng.randint(12, 15)
    ordered = sorted(courses, key=lambda c: (-c["credit"], c["name"]))
    sessions = [{"name": c["name"], "credit": c["credit"]} for c in ordered[:target]]

    # 课程数超过目标：只保留学分最高的前 target 门
    if len(sessions) >= target:
        return sessions[:target]

    # 轮转补第 2 节，优先学分高的
    guard = 0
    while len(sessions) < target and guard < 100:
        guard += 1
        counts: dict[str, int] = {}
        for s in sessions:
            counts[s["name"]] = counts.get(s["name"], 0) + 1
        candidates = [c for c in ordered if counts.get(c["name"], 0) < 2]
        if not candidates:
            break
        pick = max(candidates, key=lambda c: (c["credit"], -counts.get(c["name"], 0)))
        sessions.append({"name": pick["name"], "credit": pick["credit"]})
    return sessions


def place_sessions(sessions: list[dict], rng: random.Random,
                   room_key: str = "", is_current: bool = False) -> list[dict]:
    """把节次排进 周一~周五 × 5 大节 的格子，每天不超过 3 节。"""
    used: set[tuple[int, int]] = set()
    day_load = {d: 0 for d in range(1, 6)}
    day_courses: dict[int, set[str]] = {d: set() for d in range(1, 6)}
    out = []

    for s in sessions:
        choices = []
        for d in range(1, 6):
            if day_load[d] >= 3 or s["name"] in day_courses[d]:
                continue
            for slot in SLOTS:
                if (d, slot[0]) in used:
                    continue
                # 权重：任务少的白天优先，晚上（第 5 大节）少排
                weight = (4 - day_load[d]) + (0 if slot[0] < 5 else -0.8)
                choices.append((d, slot, max(weight, 0.1)))
        if not choices:
            break

        total = sum(w for _, _, w in choices)
        r = rng.uniform(0, total)
        acc = 0.0
        chosen = choices[-1]
        for c in choices:
            acc += c[2]
            if r <= acc:
                chosen = c
                break

        d, slot, _ = chosen
        used.add((d, slot[0]))
        day_load[d] += 1
        day_courses[d].add(s["name"])
        weeks = "1-8周" if (s["credit"] <= 1 and not is_current) else "1-16周"
        out.append({
            "weekday": d,
            "slot": slot[0],
            "period": slot[1],
            "start_time": slot[2],
            "end_time": slot[3],
            "course_name": s["name"],
            "teacher": teacher_of(s["name"]),
            "location": room_of(f"{room_key}|{s['name']}"),
            "weeks": weeks,
        })
    return out


def main() -> None:
    conn = sqlite3.connect(DB)
    cur = conn.cursor()

    cur.executescript("""
        DROP TABLE IF EXISTS schedule;
        DROP TABLE IF EXISTS campus_places;
        DROP TABLE IF EXISTS academic_calendar;

        CREATE TABLE schedule (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id  TEXT NOT NULL REFERENCES students (student_id),
            term        TEXT NOT NULL,
            weekday     INTEGER NOT NULL,
            slot        INTEGER NOT NULL,
            period      TEXT NOT NULL,
            start_time  TEXT,
            end_time    TEXT,
            course_name TEXT NOT NULL,
            teacher     TEXT,
            location    TEXT,
            weeks       TEXT,
            UNIQUE (student_id, term, weekday, slot)
        );
        CREATE INDEX idx_schedule_lookup ON schedule (student_id, term);

        CREATE TABLE campus_places (
            place_id      INTEGER PRIMARY KEY AUTOINCREMENT,
            name          TEXT NOT NULL,
            category      TEXT,
            alias         TEXT,
            location      TEXT,
            weekday_hours TEXT,
            weekend_hours TEXT,
            phone         TEXT,
            note          TEXT
        );

        CREATE TABLE academic_calendar (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            term       TEXT,
            event      TEXT,
            start_date TEXT,
            end_date   TEXT,
            note       TEXT
        );
    """)

    # ---------- 课表 ----------
    students = [r[0] for r in cur.execute("SELECT student_id FROM students").fetchall()]
    term_courses: dict[tuple[str, str], list[tuple[str, float]]] = {}
    for sid, term, name, credit in cur.execute("""
        SELECT sc.student_id, sc.term, c.course_name, c.credit
        FROM scores sc JOIN courses c ON c.course_id = sc.course_id
        ORDER BY sc.student_id, sc.term, c.credit DESC
    """):
        term_courses.setdefault((sid, term), []).append((name, credit))

    current = "2026-2027学年第一学期"
    rows = []
    for sid in students:
        terms = sorted(t for s, t in term_courses if s == sid)
        for term in terms:
            seed = zlib.crc32(f"{sid}|{term}".encode()) & 0xFFFFFFFF
            rng = random.Random(seed)
            courses = make_term_courses(term_courses[(sid, term)], term == current)
            sessions = make_sessions(courses, rng)
            placed = place_sessions(sessions, rng, room_key=f"{sid}|{term}",
                                    is_current=(term == current))
            for p in placed:
                rows.append((sid, term, p["weekday"], p["slot"], p["period"],
                             p["start_time"], p["end_time"], p["course_name"],
                             p["teacher"], p["location"], p["weeks"]))

    cur.executemany("""
        INSERT INTO schedule
            (student_id, term, weekday, slot, period, start_time, end_time,
             course_name, teacher, location, weeks)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, rows)

    # ---------- 场所 ----------
    cur.executemany("""
        INSERT INTO campus_places
            (name, category, alias, location, weekday_hours, weekend_hours, phone, note)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, PLACES)

    # ---------- 校历 ----------
    cur.executemany("""
        INSERT INTO academic_calendar (term, event, start_date, end_date, note)
        VALUES (?, ?, ?, ?, ?)
    """, CALENDAR)

    conn.commit()

    print("schedule:", cur.execute("SELECT COUNT(*) FROM schedule").fetchone()[0])
    print("  students:", cur.execute("SELECT COUNT(DISTINCT student_id) FROM schedule").fetchone()[0])
    print("  terms:", cur.execute("SELECT COUNT(DISTINCT term) FROM schedule").fetchone()[0])
    print("campus_places:", cur.execute("SELECT COUNT(*) FROM campus_places").fetchone()[0])
    print("academic_calendar:", cur.execute("SELECT COUNT(*) FROM academic_calendar").fetchone()[0])

    print("\n每学期每周节次（样例学生）：")
    for term, n in cur.execute("""
        SELECT term, COUNT(*) FROM schedule WHERE student_id = '3125160144'
        GROUP BY term ORDER BY term
    """):
        print(f"  {term}: {n} 节")

    print("\n本周课表（样例）：")
    for r in cur.execute("""
        SELECT weekday, period, start_time, course_name, teacher, location
        FROM schedule WHERE student_id = '3125160144' AND term = ?
        ORDER BY weekday, slot LIMIT 20
    """, (current,)):
        print("  ", r)
    conn.close()


if __name__ == "__main__":
    main()
