# UniGo

UniGo is a university registration web portal. Students sign in with a password (and optionally a live face check), see their weekly class schedule, choose and drop courses, and read their transcript. Instructors and admins have their own views of the same data.

**Course project:** Databases (DB)
**Authors:** _Aljanbekova Aiym, Burbayev Tair, Rakhymzhan Arailym, Igor Tsoy_

---

## Features

- **Sign in** with username and password (JWT sessions, failed attempts are limited to 5 per 5 minutes)
- **Face ID (optional second step):** OpenCV YuNet face detector and SFace recognizer, with a random head-turn check (look straight, turn left, turn right) so a photo cannot be used. Only a 128-number face vector is stored, never the photo.
- **Schedule:** weekly timetable for a chosen term, refreshed automatically when something changes
- **Course selection:** search sections, register, drop, and swap one section for another
- **Transcript:** grades and completed courses
- **Roles:** students, instructors and admins (see the table below)

| Role | What they can do |
|---|---|
| student | See own schedule and transcript, choose / drop / change own subjects |
| instructor | See own teaching schedule, move the class times of own sections |
| admin | Everything, for any student; edit sections (course, room, teacher); remove a user's saved face |

---

## Tech stack

| Part | Technology |
|---|---|
| Backend | Python 3.11, FastAPI, Uvicorn |
| Database | PostgreSQL (we use Neon) through `psycopg2` |
| Authentication | JWT (`pyjwt`), scrypt password hashes |
| Face ID | OpenCV (`opencv-python-headless`), NumPy, Pillow |
| Frontend | One page, `index.html`, served by the backend at `/` |

---

## Project structure

```
Unigo/
├── main.py              # FastAPI app: login, Face ID, serves index.html
├── schedule_api.py      # Schedule, course selection and transcript API
├── index.html           # The website (Schedule, Course selection, Transcript, Face ID tabs)
├── setup_db.py          # Creates the tables and demo accounts (deletes old tables!)
├── get_models.py        # Downloads the two face models into models/
├── face_setup.sql       # Adds the two Face ID columns to the users table
├── 01_schema.sql ... 08_schedule.sql, auth.sql   # Database scripts used by setup_db.py
├── requirements.txt     # Python libraries
└── models/              # Face models (.onnx), downloaded separately
```

> The `.onnx` model files are not in this repository (about 38 MB). Step 4 downloads them.

---

## How to run it (Windows PowerShell)

### 1. Requirements

- Python 3.11 or newer: `python --version`
- Git: `git --version`
- A PostgreSQL database (a free Neon database works, or PostgreSQL on your own computer)

### 2. Get the code

```powershell
git clone https://github.com/aiymalj08-gif/Unigo.git
cd Unigo
```

### 3. Install the libraries

```powershell
pip install -r requirements.txt
```

### 4. Download the face models

The server will not start without them.

```powershell
python get_models.py
```

If that does not work, download them by hand:

```powershell
New-Item -ItemType Directory -Force models | Out-Null
curl.exe -L -o models\face_detection_yunet_2023mar.onnx https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx
curl.exe -L -o models\face_recognition_sface_2021dec.onnx https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx
Get-Item models\*.onnx | Select Name, Length
```

The two sizes should be about **232,589** and **38,696,353** bytes. If a file is 0 bytes or much smaller, delete it and download it again.

(If your Windows user name has non-English letters, the server copies the models to `C:\Users\Public\unigo_models` by itself. You do not need to do anything.)

### 5. Tell the app which database to use

Use **one** of these two ways. The connection string looks like `postgresql://USER:PASSWORD@HOST:5432/DBNAME?sslmode=require` (Neon shows it in the dashboard under **Connect**).

**Option A: a file.** Create a file named `database_url.txt` in the project folder that contains only that one line.

```powershell
Set-Content database_url.txt "postgresql://USER:PASSWORD@HOST:5432/neondb?sslmode=require"
```

**Option B: an environment variable** (lost when PowerShell is closed):

```powershell
$env:DATABASE_URL = "postgresql://USER:PASSWORD@HOST:5432/neondb?sslmode=require"
```

For PostgreSQL on your own computer, the line is `postgresql://postgres:YOURPASSWORD@localhost:5432/postgres`.

> `database_url.txt` contains a password. It is listed in `.gitignore` and must never be uploaded to GitHub.

### 6. Create the tables and demo accounts

> **Warning:** this **deletes** all UniGo tables in that database and creates them again with sample data. Do it only on an empty or a test database. If you were given access to our existing database with data already in it, **skip this step.**

```powershell
python setup_db.py
```

Type `yes` when it asks. It prints the demo accounts at the end. Then add the Face ID columns (safe to run more than once):

```powershell
python -c "import psycopg2; from main import DB_CONFIG; c=psycopg2.connect(**DB_CONFIG); cur=c.cursor(); cur.execute(open('face_setup.sql',encoding='utf-8').read()); c.commit(); print('FACE SETUP OK')"
```

You can also run `face_setup.sql` in DBeaver or psql instead.

### 7. Start the website

```powershell
uvicorn main:app --reload
```

When you see `Application startup complete.`, open **http://127.0.0.1:8000**

Stop the server with `Ctrl + C`.

The login-token secret is created automatically the first time and saved in a file called `.jwt_secret`. You can set your own with `$env:JWT_SECRET = "any long random text"`.

---

## Demo accounts

Created by `python setup_db.py`. These are sample accounts for testing only.

| Role | Username | Password |
|---|---|---|
| admin | `admin` | `admin12345` |
| student | `tair` | `tair123456` |
| student | `student1` | `student123` |
| instructor | `teacher1` | `teacher123` |

---

## How to use the website

1. Open http://127.0.0.1:8000 and sign in (for example `student1` / `student123`).
2. **Schedule:** pick a term (for example 2026 Fall) to see the weekly timetable.
3. **Course selection:** search for sections, register for one, drop it, or swap it for another.
4. **Transcript:** see grades and completed courses.
5. **Face ID:** enter your password, then follow the on-screen steps in front of the camera (look straight, then turn left and right in the order shown). After that, signing in asks for the password **and** a live face check. You can delete your saved face here at any time.

The browser asks for camera permission. It works on `127.0.0.1` / `localhost`. If someone loses access because of Face ID, an admin can remove the saved face so the user can sign in with the password only.

---

## API overview

Interactive documentation is available while the server runs: **http://127.0.0.1:8000/docs**

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/login` | Password login (may ask for a face check next) |
| POST | `/api/login/face` | Finish login with the face photos |
| GET | `/api/me` | Current user |
| GET | `/api/face/status` | Is a face saved for this user |
| POST | `/api/face/challenge` | Start a face enrollment check |
| POST | `/api/face/enroll` | Save the user's face (needs password) |
| POST | `/api/face/remove` | Delete the user's face (needs password) |
| DELETE | `/api/users/{username}/face` | Admin: remove a user's face |
| GET | `/api/terms` | Available terms |
| GET | `/api/schedule?year=&semester=` | Schedule for a term |
| GET | `/api/schedule/version` | Number that changes when the schedule changes |
| GET | `/api/sections?year=&semester=&q=` | Search sections |
| POST | `/api/registrations` | Register for a section |
| DELETE | `/api/registrations/{section_id}` | Drop a section |
| POST | `/api/registrations/swap` | Swap one section for another |
| PUT / DELETE | `/api/meetings/{meeting_id}` | Change or delete a class time |
| POST | `/api/sections/{section_id}/meetings` | Add a class time |
| PATCH | `/api/sections/{section_id}` | Admin: edit a section |
| GET | `/api/lookups` | Lists used by the edit forms |
| GET | `/api/transcript` | Transcript (admins add `?student_id=`) |

---

## Settings (all optional)

| Variable | Meaning | Default |
|---|---|---|
| `DATABASE_URL` | Database connection string (instead of `database_url.txt`) | `database_url.txt`, then local PostgreSQL |
| `JWT_SECRET` | Secret for login tokens | random, saved in `.jwt_secret` |
| `FACE_MIN_SIM` | How strict face matching is (higher = stricter) | `0.363` |
| `LIVE_TURN_MIN`, `LIVE_CENTER_MAX`, `LIVE_SAME_MIN` | Head-turn check limits | `0.15`, `0.10`, `0.25` |
| `LIVE_LEFT_SIGN` | Set to `-1` if left and right come out swapped | `1` |

---

## Troubleshooting

| Problem | Solution |
|---|---|
| `Model ... is missing or broken (size 0 bytes)` or `Failed to parse ONNX model` | The model download failed. Delete the `.onnx` files in `models` and repeat step 4. |
| `connection refused` / `password authentication failed` | Check the line in `database_url.txt` (or `$env:DATABASE_URL`). Neon needs `?sslmode=require` at the end. |
| `relation "users" does not exist` | The tables are missing. Run step 6 (only on a database you may reset). |
| Face ID tab says it is not set up on the server | Run the `face_setup.sql` command from step 6. |
| `ModuleNotFoundError` | Run `pip install -r requirements.txt` again. |
| Port 8000 is busy | Start with `uvicorn main:app --reload --port 8001` |
| `export` / `python3` not recognized | Those are Linux commands. PowerShell uses `$env:NAME = "value"` and `python`. |
| Wrong password 5 times: "Too many failed attempts" | Wait 5 minutes, or restart the server. |

---

## Security notes

- `database_url.txt` and `.jwt_secret` hold secrets and are in `.gitignore`. Never upload them to GitHub.
- Passwords are stored as scrypt hashes. Face data is stored as a 128-number vector, not as a photo.
- The demo passwords above are for testing only. Do not use them on a real system.
## SQL Scripts

The SQL implementation is organized into five separate files, each responsible for a specific part of the database:

| File | Description |
|---|---|
| `01-schema.sql` | Creates the six database tables (departments, instructors, courses, students, sections, and enrollments), including primary keys, foreign keys, constraints, and relationships. |
| `02-data.sql` | Populates the database with sample records using INSERT statements and PostgreSQL `generate_series()`. |
| `03-queries.sql` | Contains SQL queries demonstrating JOINs, filtering, sorting, aggregate functions, GROUP BY, HAVING, and data retrieval across multiple tables. |
| `04-views-indexes.sql` | Creates the `v_student_transcript` view and an index on enrollments. Also includes EXPLAIN ANALYZE statements to examine query execution performance. |
| `05-function-triggers.sql` | Implements the `get_student_gpa()` function to calculate student GPA and the `check_section_capacity()` trigger to prevent registrations when a course section reaches its capacity. |

### Execution Order

To set up the database, execute the SQL scripts in the following order:

1. `01-schema.sql` – Create database tables.
2. `02-data.sql` – Insert sample data.
3. `03-queries.sql` – Execute database queries.
4. `04-views-indexes.sql` – Create views and indexes.
5. `05-function-triggers.sql` – Create functions and triggers.

The scripts can be executed through DBeaver's SQL Editor or using PostgreSQL's `psql` command-line tool.