"""Schedule, course selection and transcript API.

Plug into main.py with two lines (at the very end of main.py, after `app` is created):

    from schedule_api import build_router
    app.include_router(build_router())

Needs the SQL scripts 06_transcript.sql and 08_schedule.sql to be run first.
Uses DB_CONFIG from main.py and the `users` table (auth.sql) for roles:
    student    – sees own schedule/transcript, chooses / drops / changes own subjects
    instructor – sees own teaching schedule, moves the class times of own sections
    admin      – everything, for any student; edits sections (course, room, teacher)
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import time
from typing import Callable, Optional

import jwt
import psycopg2
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from psycopg2 import errors as pgerr
from psycopg2.extras import RealDictCursor
from pydantic import BaseModel, Field, PositiveInt, model_validator


# --------------------------------------------------------------------------- DB
def _main():
    import main  # imported lazily: main.py imports this file, so no circular import at load time
    return main


@contextmanager
def db():
    """One connection per request; commit on success, roll back on any error."""
    cfg = getattr(_main(), "DB_CONFIG", None)
    conn = psycopg2.connect(**cfg) if cfg else psycopg2.connect(os.environ["DATABASE_URL"])
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                yield cur
    finally:
        conn.close()


def _db_error(e: psycopg2.Error) -> HTTPException:
    """Turn a database error into a readable HTTP error (messages come from our triggers)."""
    msg = (e.diag.message_primary or str(e)).strip()
    if isinstance(e, pgerr.UniqueViolation) and "section_meetings" in (e.diag.constraint_name or ""):
        return HTTPException(409, "This section already has a class at that day and time.")
    if isinstance(e, pgerr.RaiseException):                         # our own RAISE EXCEPTION
        return HTTPException(409, msg)
    if isinstance(e, (pgerr.CheckViolation, pgerr.ForeignKeyViolation,
                      pgerr.UniqueViolation, pgerr.NotNullViolation,
                      pgerr.InvalidDatetimeFormat, pgerr.InvalidTextRepresentation)):
        return HTTPException(400, msg)
    return HTTPException(500, "Database error: " + msg)


# ------------------------------------------------------------------------- auth
_SECRET_NAMES = ("JWT_SECRET", "SECRET_KEY", "JWT_SECRET_KEY", "SECRET", "JWT_KEY")


def _jwt_secret() -> str:
    m = _main()
    for name in _SECRET_NAMES:
        if getattr(m, name, None):
            return getattr(m, name)
    for name in _SECRET_NAMES:
        if os.environ.get(name):
            return os.environ[name]
    raise HTTPException(500, "JWT secret not found in main.py (expected one of: " + ", ".join(_SECRET_NAMES) + ")")


def get_current_user(authorization: Optional[str] = Header(None)) -> dict:
    """Reads 'Authorization: Bearer <jwt>' and loads the user row from `users`."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Not signed in.")
    token = authorization.split(" ", 1)[1]
    try:
        payload = jwt.decode(token, _jwt_secret(),
                             algorithms=[getattr(_main(), "JWT_ALGORITHM", "HS256")])
    except jwt.PyJWTError:
        raise HTTPException(401, "Session expired, please sign in again.")

    ident = next((payload[k] for k in ("user_id", "uid", "sub", "username") if payload.get(k) is not None), None)
    if ident is None:
        raise HTTPException(401, "Token has no user.")
    by_id = isinstance(ident, int) or str(ident).isdigit()
    with db() as cur:
        cur.execute(
            "SELECT user_id, username, role, student_id, instructor_id FROM users WHERE "
            + ("user_id = %s" if by_id else "username = %s"),
            (int(ident) if by_id else ident,),
        )
        user = cur.fetchone()
    if not user:
        raise HTTPException(401, "User no longer exists.")
    return dict(user)


# ----------------------------------------------------------------------- models
class Registration(BaseModel):
    section_id: PositiveInt
    student_id: Optional[PositiveInt] = None          # admins only


class Swap(BaseModel):
    old_section_id: PositiveInt
    new_section_id: PositiveInt
    student_id: Optional[PositiveInt] = None          # admins only


class Meeting(BaseModel):
    day: int = Field(ge=1, le=6)                       # 1 = Mon … 6 = Sat
    start: time
    end: time

    @model_validator(mode="after")
    def _order(self):
        if self.start >= self.end:
            raise ValueError("Start time must be before end time")
        return self


class SectionPatch(BaseModel):
    course_id: Optional[PositiveInt] = None
    instructor_id: Optional[PositiveInt] = None
    room_number: Optional[str] = Field(None, min_length=1, max_length=20)
    capacity: Optional[PositiveInt] = None


# ---------------------------------------------------------------------- helpers
def _term(cur, year: Optional[int], semester: Optional[str]) -> tuple[int, str]:
    if year and semester:
        return year, semester
    cur.execute("SELECT year, semester FROM fn_current_term();")
    t = cur.fetchone()
    return t["year"], t["semester"]


def _student_for(user: dict, student_id: Optional[int], write: bool = False) -> int:
    """Which student the request is about. Students can only touch themselves."""
    if user["role"] == "student":
        if student_id and student_id != user["student_id"]:
            raise HTTPException(403, "You can only see or change your own data.")
        return user["student_id"]
    if user["role"] == "admin" or (user["role"] == "instructor" and not write):
        if not student_id:
            raise HTTPException(400, "student_id is required.")
        return student_id
    raise HTTPException(403, "Only students and admins can change registrations.")


def _can_edit_section(cur, user: dict, section_id: int) -> None:
    if user["role"] == "admin":
        return
    if user["role"] == "instructor":
        cur.execute("SELECT 1 FROM sections WHERE section_id = %s AND instructor_id = %s;",
                    (section_id, user["instructor_id"]))
        if cur.fetchone():
            return
    raise HTTPException(403, "You can only change the times of your own sections.")


# ----------------------------------------------------------------------- router
def build_router(current_user: Callable[..., dict] = get_current_user) -> APIRouter:
    """`current_user` can be replaced with main.py's own dependency if it returns
    a dict/row with keys role, student_id, instructor_id."""
    r = APIRouter(prefix="/api", tags=["Schedule & transcript"])
    U = Depends(current_user)

    @r.get("/me")
    def me(user: dict = U):
        return user

    @r.get("/terms")
    def terms(user: dict = U):
        with db() as cur:
            cur.execute("""
                SELECT DISTINCT year, semester,
                       CASE semester WHEN 'Spring' THEN 1 WHEN 'Summer' THEN 2 ELSE 3 END AS o
                FROM sections ORDER BY year DESC, o DESC;""")
            rows = [{"year": x["year"], "semester": x["semester"]} for x in cur.fetchall()]
            y, s = _term(cur, None, None)
        return {"current": {"year": y, "semester": s}, "terms": rows}

    # cheap endpoint the browser polls every few seconds; changes on ANY schedule edit
    @r.get("/schedule/version")
    def schedule_version():
        with db() as cur:
            cur.execute("SELECT version, changed_at FROM schedule_version;")
            return cur.fetchone()

    @r.get("/schedule")
    def schedule(year: Optional[int] = None, semester: Optional[str] = None,
                 student_id: Optional[int] = None, instructor_id: Optional[int] = None,
                 user: dict = U):
        with db() as cur:
            y, s = _term(cur, year, semester)
            if user["role"] == "instructor" and not student_id:
                who, view, wid = "instructor", "v_instructor_schedule", user["instructor_id"]
            elif user["role"] == "admin" and instructor_id:
                who, view, wid = "instructor", "v_instructor_schedule", instructor_id
            else:
                who, view, wid = "student", "v_student_schedule", _student_for(user, student_id)
            col = "instructor_id" if who == "instructor" else "student_id"
            cur.execute(f"""
                SELECT section_id, meeting_id, day_of_week AS day,
                       to_char(start_time, 'HH24:MI') AS start, to_char(end_time, 'HH24:MI') AS "end",
                       course_code, course_name, credits, room_number, instructor_name
                FROM {view} WHERE {col} = %s AND year = %s AND semester = %s
                ORDER BY day_of_week, start_time;""", (wid, y, s))
            classes = cur.fetchall()
        credits = sum({c["section_id"]: c["credits"] for c in classes}.values())
        return {"year": y, "semester": s, "who": who, "id": wid,
                "credits": credits, "classes": classes}

    # catalog for the "Course selection" tab: every section of the term, with free seats,
    # whether the student already has it and whether it clashes with their classes
    @r.get("/sections")
    def sections(year: Optional[int] = None, semester: Optional[str] = None,
                 q: str = Query("", max_length=60), student_id: Optional[int] = None,
                 user: dict = U):
        with db() as cur:
            y, s = _term(cur, year, semester)
            sid = _student_for(user, student_id) if (user["role"] == "student" or student_id) else None
            cur.execute("""
                SELECT v.*,
                       v.capacity - v.seats_taken AS seats_left,
                       EXISTS (SELECT 1 FROM enrollments e
                               WHERE e.section_id = v.section_id AND e.student_id = %(sid)s
                                 AND e.enrollment_status = 'registered')            AS registered,
                       EXISTS (SELECT 1 FROM section_meetings m1
                               JOIN v_student_schedule ss
                                 ON ss.student_id = %(sid)s AND ss.year = v.year AND ss.semester = v.semester
                                AND ss.section_id <> v.section_id
                                AND ss.day_of_week = m1.day_of_week
                                AND ss.start_time < m1.end_time AND m1.start_time < ss.end_time
                               WHERE m1.section_id = v.section_id)                   AS clashes,
                       EXISTS (SELECT 1 FROM v_student_schedule ss
                               WHERE ss.student_id = %(sid)s AND ss.year = v.year AND ss.semester = v.semester
                                 AND ss.course_code = v.course_code AND ss.section_id <> v.section_id) AS same_course_taken
                FROM v_section_schedule v
                WHERE v.year = %(y)s AND v.semester = %(s)s
                  AND (%(q)s = '' OR v.course_code ILIKE %(like)s OR v.course_name ILIKE %(like)s
                       OR v.instructor_name ILIKE %(like)s)
                ORDER BY v.course_code, v.section_id;""",
                {"sid": sid, "y": y, "s": s, "q": q, "like": f"%{q}%"})
            return {"year": y, "semester": s, "student_id": sid, "sections": cur.fetchall()}

    # --- choose / drop / change a subject (all rules live in the database) ---
    @r.post("/registrations", status_code=201)
    def register(data: Registration, user: dict = U):
        sid = _student_for(user, data.student_id, write=True)
        try:
            with db() as cur:
                cur.execute("SELECT fn_register(%s, %s) AS enrollment_id;", (sid, data.section_id))
                return {"status": "success", **cur.fetchone()}
        except psycopg2.Error as e:
            raise _db_error(e)

    @r.delete("/registrations/{section_id}")
    def drop(section_id: int, student_id: Optional[int] = None, user: dict = U):
        sid = _student_for(user, student_id, write=True)
        try:
            with db() as cur:
                cur.execute("SELECT fn_drop(%s, %s);", (sid, section_id))
            return {"status": "success"}
        except psycopg2.Error as e:
            raise _db_error(e)

    @r.post("/registrations/swap")
    def swap(data: Swap, user: dict = U):
        sid = _student_for(user, data.student_id, write=True)
        try:
            with db() as cur:
                cur.execute("SELECT fn_swap(%s, %s, %s) AS enrollment_id;",
                            (sid, data.old_section_id, data.new_section_id))
                return {"status": "success", **cur.fetchone()}
        except psycopg2.Error as e:
            raise _db_error(e)

    # --- edit class times (admin, or the instructor of that section) ---
    @r.put("/meetings/{meeting_id}")
    def move_meeting(meeting_id: int, data: Meeting, user: dict = U):
        try:
            with db() as cur:
                cur.execute("SELECT section_id FROM section_meetings WHERE meeting_id = %s;", (meeting_id,))
                row = cur.fetchone()
                if not row:
                    raise HTTPException(404, "Class not found.")
                _can_edit_section(cur, user, row["section_id"])
                cur.execute("""UPDATE section_meetings SET day_of_week = %s, start_time = %s, end_time = %s
                               WHERE meeting_id = %s;""", (data.day, data.start, data.end, meeting_id))
            return {"status": "success"}
        except psycopg2.Error as e:
            raise _db_error(e)

    @r.post("/sections/{section_id}/meetings", status_code=201)
    def add_meeting(section_id: int, data: Meeting, user: dict = U):
        try:
            with db() as cur:
                _can_edit_section(cur, user, section_id)
                cur.execute("""INSERT INTO section_meetings (section_id, day_of_week, start_time, end_time)
                               VALUES (%s, %s, %s, %s) RETURNING meeting_id;""",
                            (section_id, data.day, data.start, data.end))
                return {"status": "success", **cur.fetchone()}
        except psycopg2.Error as e:
            raise _db_error(e)

    @r.delete("/meetings/{meeting_id}")
    def delete_meeting(meeting_id: int, user: dict = U):
        with db() as cur:
            cur.execute("SELECT section_id FROM section_meetings WHERE meeting_id = %s;", (meeting_id,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(404, "Class not found.")
            _can_edit_section(cur, user, row["section_id"])
            cur.execute("DELETE FROM section_meetings WHERE meeting_id = %s;", (meeting_id,))
        return {"status": "success"}

    # --- admin: change the subject / teacher / room of a section ---
    @r.patch("/sections/{section_id}")
    def edit_section(section_id: int, data: SectionPatch, user: dict = U):
        if user["role"] != "admin":
            raise HTTPException(403, "Only admins can change sections.")
        fields = data.model_dump(exclude_none=True)
        if not fields:
            raise HTTPException(400, "Nothing to change.")
        sets = ", ".join(f"{k} = %s" for k in fields)          # keys come from the model, not the user
        try:
            with db() as cur:
                cur.execute(f"UPDATE sections SET {sets} WHERE section_id = %s RETURNING section_id;",
                            (*fields.values(), section_id))
                if not cur.fetchone():
                    raise HTTPException(404, "Section not found.")
            return {"status": "success"}
        except psycopg2.Error as e:
            raise _db_error(e)

    @r.get("/lookups")
    def lookups(user: dict = U):
        """Courses and instructors for the admin dropdowns."""
        with db() as cur:
            cur.execute("SELECT course_id, course_code, course_name, credits FROM courses ORDER BY course_code;")
            courses = cur.fetchall()
            cur.execute("""SELECT instructor_id, first_name || ' ' || last_name AS name
                           FROM instructors ORDER BY last_name, first_name;""")
            return {"courses": courses, "instructors": cur.fetchall()}

    # --- transcript ---
    @r.get("/transcript")
    def transcript(student_id: Optional[int] = None, user: dict = U):
        sid = _student_for(user, student_id)
        with db() as cur:
            cur.execute("SELECT * FROM v_transcript_summary WHERE student_id = %s;", (sid,))
            summary = cur.fetchone()
            if not summary:
                raise HTTPException(404, "Student not found.")
            cur.execute("""SELECT term_label, credits_taken, credits_earned, term_gpa
                           FROM v_transcript_terms WHERE student_id = %s
                           ORDER BY acad_start, term_order;""", (sid,))
            terms = cur.fetchall()
            cur.execute("""SELECT term_label, course_code, course_name, credits, score, grade,
                                  gpa_points, traditional, is_retake
                           FROM v_transcript WHERE student_id = %s
                           ORDER BY acad_start, term_order, course_code;""", (sid,))
            rows = cur.fetchall()
        for t in terms:
            t["courses"] = [x for x in rows if x["term_label"] == t["term_label"]]
        return {"student": summary, "terms": terms}

    return r
