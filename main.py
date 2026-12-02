"""UniGo — University Registration System (FastAPI + PostgreSQL) + Face ID (OpenCV).

Run:   uvicorn main:app --reload        then open http://127.0.0.1:8000

The database address is read from the DATABASE_URL environment variable,
or from the file database_url.txt next to this file (one line, e.g. the
connection string from Neon: postgresql://user:pass@host/neondb?sslmode=require).

Face ID needs (once):  psql ... -f face_setup.sql   and   python get_models.py
"""
import hashlib
import hmac
import io
import os
import secrets
import shutil
import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

import cv2
import jwt
import numpy as np
import psycopg2
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from PIL import Image
from psycopg2 import Binary, errors
from psycopg2.extras import RealDictCursor
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent


# ------------------------------------------------------------------ settings
def _database_url() -> str:
    if os.environ.get("DATABASE_URL"):
        return os.environ["DATABASE_URL"].strip()
    f = BASE_DIR / "database_url.txt"
    if f.exists() and f.read_text().strip():
        return f.read_text().strip()
    return "postgresql://postgres@localhost:5432/postgres"


DB_CONFIG = {"dsn": _database_url()}

# Secret used to sign login tokens. Set JWT_SECRET in production; for a local
# project a random secret is generated once and saved in .jwt_secret.
_secret_file = BASE_DIR / ".jwt_secret"
JWT_SECRET = os.environ.get("JWT_SECRET") or (
    _secret_file.read_text().strip() if _secret_file.exists() else None)
if not JWT_SECRET:
    JWT_SECRET = secrets.token_hex(32)
    _secret_file.write_text(JWT_SECRET)
JWT_ALGORITHM = "HS256"
TOKEN_HOURS = 8


@contextmanager
def dbcur():
    """One connection per request; commit on success, roll back on error, always close."""
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                yield cur
    finally:
        conn.close()


# ------------------------------------------------------------------ passwords
# Stored as scrypt$<salt hex>$<hash hex>  (the older <salt hex>$<hash hex> is accepted too)
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    parts = stored.split("$")
    if len(parts) == 3 and parts[0] == "scrypt":
        parts = parts[1:]
    if len(parts) != 2:
        return False
    try:
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(parts[0]), n=2**14, r=8, p=1)
    except ValueError:
        return False
    return hmac.compare_digest(digest.hex(), parts[1])


DUMMY_HASH = hash_password("dummy")
FAILS: dict[str, list[float]] = defaultdict(list)


def throttle(key: str, now: float, add: bool = False):
    """At most 5 failed attempts per 5 minutes for one key."""
    FAILS[key] = [t for t in FAILS[key] if now - t < 300]
    if add:
        FAILS[key].append(now)
    elif len(FAILS[key]) >= 5:
        raise HTTPException(429, "Too many failed attempts. Try again in 5 minutes.")


# ------------------------------------------------------------------ app
app = FastAPI(title="UniGo — University Registration System")
bearer = HTTPBearer(auto_error=False)


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    """Full session token -> user row (user_id, username, role, student_id, instructor_id).
    A half-finished face login token has a 'scope' and is refused here."""
    if cred is None:
        raise HTTPException(401, "Not signed in.")
    try:
        payload = jwt.decode(cred.credentials, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(401, "Session expired, please sign in again.")
    if payload.get("scope"):
        raise HTTPException(401, "Face verification required.")
    try:
        uid = int(payload.get("sub"))
    except (TypeError, ValueError):
        raise HTTPException(401, "Token has no user.")
    with dbcur() as cur:
        cur.execute("SELECT user_id, username, role, student_id, instructor_id FROM users WHERE user_id = %s;", (uid,))
        user = cur.fetchone()
    if not user:
        raise HTTPException(401, "User no longer exists.")
    return dict(user)


class LoginForm(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=200)


def session_out(user: dict, now: float) -> dict:
    token = jwt.encode({"sub": str(user["user_id"]), "role": user["role"],
                        "exp": int(now) + TOKEN_HOURS * 3600}, JWT_SECRET, algorithm=JWT_ALGORITHM)
    return {"token": token, "username": user["username"], "role": user["role"]}


def find_user(username: str) -> dict | None:
    """User row incl. has_face. Works before face_setup.sql was run (then nobody has a face)."""
    try:
        with dbcur() as cur:
            cur.execute("SELECT user_id, username, password_hash, role, face_encoding IS NOT NULL AS has_face "
                        "FROM users WHERE username = %s;", (username,))
            return cur.fetchone()
    except errors.UndefinedColumn:
        with dbcur() as cur:
            cur.execute("SELECT user_id, username, password_hash, role, false AS has_face "
                        "FROM users WHERE username = %s;", (username,))
            return cur.fetchone()


@app.post("/api/login", tags=["Auth"])
def login(form: LoginForm, request: Request):
    now = time.time()
    key = f"{form.username.lower()}|{request.client.host if request.client else ''}"
    throttle(key, now)
    user = find_user(form.username)
    ok = verify_password(form.password, user["password_hash"] if user else DUMMY_HASH)
    if not (user and ok):
        throttle(key, now, add=True)
        raise HTTPException(401, "Wrong username or password.")
    if user["has_face"]:  # second step: live face check
        token, steps = new_challenge(user["user_id"], "face_pending", now)
        return {"face_required": True, "face_token": token, "steps": steps}
    return session_out(user, now)


# ------------------------------------------------------------------ Face ID (OpenCV YuNet + SFace)
FACE_MIN_SIM = float(os.environ.get("FACE_MIN_SIM", "0.363"))  # cosine similarity; higher = stricter
MAX_PHOTO_BYTES = 3 * 1024 * 1024
MODELS = BASE_DIR / "models"


def _ascii_model(name: str) -> str:
    """OpenCV on Windows can't open paths with non-ASCII characters (e.g. a Cyrillic user name).
    If the path is not ASCII, copy the model to an ASCII-only folder and load it from there."""
    src = MODELS / name
    if not src.exists() or src.stat().st_size < 10_000:
        size = src.stat().st_size if src.exists() else 0
        raise RuntimeError(f"Model {src} is missing or broken (size {size} bytes). Run get_models.py again.")
    if str(src).isascii():
        return str(src)
    for base in (os.environ.get("PUBLIC"), os.environ.get("ProgramData"), "C:\\"):
        if base and str(base).isascii():
            dst_dir = Path(base) / "unigo_models"
            try:
                dst_dir.mkdir(exist_ok=True)
                dst = dst_dir / name
                if not dst.exists() or dst.stat().st_size != src.stat().st_size:
                    shutil.copyfile(src, dst)
                return str(dst)
            except OSError:
                continue
    raise RuntimeError("Could not find an ASCII-only folder for the face models. "
                       "Move the project to e.g. C:\\UniGo.")


detector = cv2.FaceDetectorYN.create(
    _ascii_model("face_detection_yunet_2023mar.onnx"), "", (320, 320), score_threshold=0.8)
recognizer = cv2.FaceRecognizerSF.create(_ascii_model("face_recognition_sface_2021dec.onnx"), "")
FACE_LOCK = threading.Lock()  # the detector keeps its input size, so one request at a time

# Liveness: the server picks a random order of head turns; the browser takes one photo per step.
LIVE_TURN_MIN = float(os.environ.get("LIVE_TURN_MIN", "0.15"))      # yaw needed for a clear turn
LIVE_CENTER_MAX = float(os.environ.get("LIVE_CENTER_MAX", "0.10"))  # yaw allowed when looking straight
LIVE_SAME_MIN = float(os.environ.get("LIVE_SAME_MIN", "0.25"))      # similarity of turned frames to the straight one
LIVE_SIGN = 1 if os.environ.get("LIVE_LEFT_SIGN", "1") != "-1" else -1  # flip if left/right come out swapped
USED_JTI: dict[str, float] = {}
CHALLENGE_TTL = 300


def head_yaw(face: np.ndarray) -> float:
    """Nose offset from the eye midpoint in eye distances: 0 = frontal. A real 3D head changes it
    when turning; a flat photo or screen barely does."""
    ex = sorted((float(face[4]), float(face[6])))
    eye_dist = max(ex[1] - ex[0], 1.0)
    return (float(face[8]) - (ex[0] + ex[1]) / 2) / eye_dist


def face_probe(file: UploadFile) -> tuple[np.ndarray, float, str]:
    """(normalized 128-number vector, head yaw, sha256 of the file) for a photo with exactly one face."""
    if file.content_type not in ("image/jpeg", "image/png"):
        raise HTTPException(415, "Upload a JPEG or PNG photo.")
    data = file.file.read(MAX_PHOTO_BYTES + 1)
    if len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "Photo is too large (max 3 MB).")
    feat, faces, yaw = None, [], 0.0
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
        img.thumbnail((1024, 1024))
        bgr = np.ascontiguousarray(np.array(img)[:, :, ::-1])
        h, w = bgr.shape[:2]
        with FACE_LOCK:
            detector.setInputSize((w, h))
            _, found = detector.detect(bgr)
            faces = [] if found is None else found
            if len(faces) == 1:
                feat = recognizer.feature(recognizer.alignCrop(bgr, faces[0])).flatten()
                yaw = head_yaw(faces[0])
    except Exception:
        raise HTTPException(400, "Could not read the image.")
    if len(faces) == 0:
        raise HTTPException(422, "No face found. Face the camera in good light.")
    if len(faces) > 1:
        raise HTTPException(422, "Only one face must be in the photo.")
    feat = feat.astype(np.float64)
    return feat / np.linalg.norm(feat), yaw, hashlib.sha256(data).hexdigest()


def new_challenge(user_id: int, scope: str, now: float) -> tuple[str, list[str]]:
    turns = ["left", "right"]
    if int.from_bytes(os.urandom(1), "big") % 2:
        turns.reverse()
    steps = ["center", *turns]
    # no "sub"/"user_id" claim on purpose: these tokens must never work as a session token
    token = jwt.encode({"fu": user_id, "scope": scope, "steps": steps, "jti": os.urandom(8).hex(),
                        "exp": int(now) + CHALLENGE_TTL}, JWT_SECRET, algorithm=JWT_ALGORITHM)
    return token, steps


def read_challenge(token: str, scope: str) -> dict:
    try:
        claims = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(401, "Face step expired. Start again.")
    if claims.get("scope") != scope or not claims.get("steps"):
        raise HTTPException(401, "Invalid token.")
    if claims["jti"] in USED_JTI:
        raise HTTPException(401, "This check was already used. Start again.")
    return claims


def burn_challenge(claims: dict, now: float):
    for k in [k for k, exp in USED_JTI.items() if exp < now]:
        USED_JTI.pop(k, None)
    USED_JTI[claims["jti"]] = now + CHALLENGE_TTL


def check_liveness(photos: list[UploadFile], steps: list[str]) -> np.ndarray:
    """Verify the head-turn sequence; return the face vector of the straight-on frame."""
    if len(photos) != len(steps):
        raise HTTPException(400, f"Expected {len(steps)} photos.")
    probes = [face_probe(p) for p in photos]
    if len({p[2] for p in probes}) != len(probes):
        raise HTTPException(422, "Liveness check failed: repeated frames.")
    for (_, yaw, _), step in zip(probes, steps):
        signed = yaw * LIVE_SIGN
        ok = (abs(yaw) <= LIVE_CENTER_MAX if step == "center"
              else signed >= LIVE_TURN_MIN if step == "left" else signed <= -LIVE_TURN_MIN)
        if not ok:
            raise HTTPException(422, {"center": "Look straight at the camera and keep still.",
                                      "left": "Turn your head clearly to your LEFT when asked.",
                                      "right": "Turn your head clearly to your RIGHT when asked."}[step])
    base = probes[steps.index("center")][0]
    for vec, _, _ in probes:
        if float(np.dot(base, vec)) < LIVE_SAME_MIN:
            raise HTTPException(422, "Liveness check failed: the face changed between frames.")
    return base


class PasswordOnly(BaseModel):
    password: str


def face_not_set_up():
    return HTTPException(503, "Face ID is not set up on the server: run face_setup.sql.")


@app.post("/api/login/face", tags=["Face ID"])
def login_face(request: Request, face_token: str = Form(...), photos: list[UploadFile] = File(...)):
    claims = read_challenge(face_token, "face_pending")
    uid, now = claims["fu"], time.time()
    key = f"face|{uid}|{request.client.host if request.client else ''}"
    throttle(key, now)
    with dbcur() as cur:
        cur.execute("SELECT user_id, username, role, face_encoding FROM users WHERE user_id = %s;", (uid,))
        u = cur.fetchone()
    if not u or u["face_encoding"] is None:
        raise HTTPException(401, "Face login is not set up.")
    known = np.frombuffer(bytes(u["face_encoding"]), dtype=np.float64)
    if known.shape != (128,) or not np.linalg.norm(known):
        raise HTTPException(401, "Face login is not set up. Enroll your face again.")
    known = known / np.linalg.norm(known)
    try:
        candidate = check_liveness(photos, claims["steps"])
    except HTTPException as e:
        if e.status_code == 422:
            throttle(key, now, add=True)
        raise
    if float(np.dot(known, candidate)) < FACE_MIN_SIM:
        throttle(key, now, add=True)
        raise HTTPException(401, "Face does not match.")
    burn_challenge(claims, now)  # a challenge can be used only once
    return session_out(u, now)


@app.get("/api/face/status", tags=["Face ID"])
def face_status(user: dict = Depends(current_user)):
    try:
        with dbcur() as cur:
            cur.execute("SELECT face_encoding IS NOT NULL AS enrolled, face_enrolled_at FROM users WHERE user_id = %s;",
                        (user["user_id"],))
            row = cur.fetchone()
    except errors.UndefinedColumn:
        raise face_not_set_up()
    return {"enrolled": bool(row and row["enrolled"]),
            "enrolled_at": row["face_enrolled_at"].isoformat() if row and row["face_enrolled_at"] else None}


@app.post("/api/face/challenge", tags=["Face ID"])
def face_challenge(user: dict = Depends(current_user)):
    token, steps = new_challenge(user["user_id"], "face_enroll", time.time())
    return {"face_token": token, "steps": steps}


@app.post("/api/face/enroll", tags=["Face ID"])
def face_enroll(password: str = Form(...), face_token: str = Form(...),
                photos: list[UploadFile] = File(...), user: dict = Depends(current_user)):
    """Save (or replace) the face of the logged-in user. Needs the password and a liveness check."""
    claims = read_challenge(face_token, "face_enroll")
    if claims["fu"] != user["user_id"]:
        raise HTTPException(401, "Invalid token.")
    with dbcur() as cur:
        cur.execute("SELECT password_hash FROM users WHERE user_id = %s;", (user["user_id"],))
        row = cur.fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        raise HTTPException(401, "Wrong password.")
    vec = check_liveness(photos, claims["steps"])
    burn_challenge(claims, time.time())
    try:
        with dbcur() as cur:
            cur.execute("UPDATE users SET face_encoding = %s, face_enrolled_at = now() WHERE user_id = %s;",
                        (Binary(vec.astype(np.float64).tobytes()), user["user_id"]))
    except errors.UndefinedColumn:
        raise face_not_set_up()
    return {"status": "success", "message": "Face saved."}


@app.post("/api/face/remove", tags=["Face ID"])
def face_remove(data: PasswordOnly, user: dict = Depends(current_user)):
    """Delete the saved face data. Needs the password again."""
    with dbcur() as cur:
        cur.execute("SELECT password_hash FROM users WHERE user_id = %s;", (user["user_id"],))
        row = cur.fetchone()
    if not row or not verify_password(data.password, row["password_hash"]):
        raise HTTPException(401, "Wrong password.")
    try:
        with dbcur() as cur:
            cur.execute("UPDATE users SET face_encoding = NULL, face_enrolled_at = NULL WHERE user_id = %s;",
                        (user["user_id"],))
    except errors.UndefinedColumn:
        raise face_not_set_up()
    return {"status": "success", "message": "Face data deleted."}


@app.delete("/api/users/{username}/face", tags=["Face ID"])
def admin_remove_face(username: str, user: dict = Depends(current_user)):
    """For someone who lost access: an admin removes the saved face so they can log in with the password only."""
    if user["role"] != "admin":
        raise HTTPException(403, "Only admins can do this.")
    with dbcur() as cur:
        cur.execute("UPDATE users SET face_encoding = NULL, face_enrolled_at = NULL "
                    "WHERE username = %s RETURNING username;", (username,))
        if cur.fetchone() is None:
            raise HTTPException(404, "User not found.")
    return {"status": "success", "message": f"Face data of {username} deleted."}


# schedule, course selection, transcript (see schedule_api.py): same login and roles
from schedule_api import build_router  # noqa: E402

app.include_router(build_router(current_user))


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(BASE_DIR / "index.html")
