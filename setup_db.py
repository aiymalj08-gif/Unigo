"""Create (or fully reset) the UniGo database and the demo accounts.

    python setup_db.py            asks for confirmation
    python setup_db.py --yes      no questions

WARNING: this DELETES all project tables and creates them again with sample data.
"""
import sys
from pathlib import Path

import psycopg2

from main import DB_CONFIG, hash_password

BASE = Path(__file__).resolve().parent
SCRIPTS = [
    "01_schema.sql",          # 6 tables
    "02_data.sql",            # sample data
    "auth.sql",               # users + roles
    "06_transcript.sql",      # grade scale, scores, transcript views
    "07_demo_transcript.sql", # demo student with a full history (optional)
    "08_schedule.sql",        # class times, course selection, live schedule
]

# username, password, role, how to find the linked student / instructor
DEMO_USERS = [
    ("admin",    "admin12345",   "admin",      None),
    ("tair",     "tair123456",   "student",    "SELECT student_id FROM students WHERE email = 'tair.burbayev@kbtu.kz'"),
    ("student1", "student123",   "student",    "SELECT e.student_id FROM enrollments e JOIN students s USING (student_id) "
                                               "WHERE e.enrollment_status = 'completed' AND s.email LIKE 'student%@kbtu.kz' "
                                               "GROUP BY e.student_id ORDER BY count(*) DESC, e.student_id LIMIT 1"),
    ("teacher1", "teacher123",   "instructor", "SELECT instructor_id FROM sections "
                                               "WHERE instructor_id IS NOT NULL AND (year, semester) = "
                                               "(SELECT year, semester FROM fn_current_term()) "
                                               "ORDER BY section_id LIMIT 1"),
]


def main() -> None:
    dsn = DB_CONFIG["dsn"]
    shown = dsn.split("@")[-1] if "@" in dsn else dsn
    print(f"Database: {shown}")
    if "--yes" not in sys.argv:
        answer = input("This will DELETE all UniGo tables in this database and recreate them. Type yes: ")
        if answer.strip().lower() != "yes":
            sys.exit("Cancelled.")

    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn, conn.cursor() as cur:
            # tables that 01_schema.sql does not know about
            cur.execute("DROP TABLE IF EXISTS users, section_meetings, schedule_version, "
                        "grade_scale, face_templates CASCADE;")
            for name in SCRIPTS:
                path = BASE / name
                if not path.exists():
                    print(f"  skip  {name} (file not found)")
                    continue
                cur.execute(path.read_text(encoding="utf-8"))
                print(f"  ok    {name}")

            for username, password, role, ref_sql in DEMO_USERS:
                ref = None
                if ref_sql:
                    cur.execute(ref_sql)
                    row = cur.fetchone()
                    if not row:
                        print(f"  skip  user {username} (no linked record)")
                        continue
                    ref = row[0]
                cur.execute(
                    "INSERT INTO users (username, password_hash, role, student_id, instructor_id) "
                    "VALUES (%s, %s, %s, %s, %s);",
                    (username, hash_password(password), role,
                     ref if role == "student" else None, ref if role == "instructor" else None),
                )
            print("\nDemo accounts (username / password):")
            for username, password, role, _ in DEMO_USERS:
                print(f"  {role:<10} {username:<9} / {password}")
    finally:
        conn.close()
    print("\nDone. Start the site with:  uvicorn main:app --reload")


if __name__ == "__main__":
    main()
