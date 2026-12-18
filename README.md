# Smart Study Planner (Hack Day 2026 · Challenge 02)

A web app that builds a **personalised study timetable** from a student's subjects, topics, exam dates and free time,
then lets them track progress and replan. Groq's LLM adds the "smart" parts on top of a deterministic scheduler.

## Run it

```bash
pip install -r requirements.txt          # fastapi, uvicorn, httpx, pydantic, python-dotenv
cp .env.example .env                      # then paste your key: GROQ_API_KEY=gsk_...
cd backend
uvicorn main:app --port 8000
```
Open **http://localhost:8000**. Check the AI setup at http://localhost:8000/api/health?check=true
(it lists the models your key can use; change `GROQ_MODEL` in `.env` if needed).

Without a key the app still works fully: AI buttons switch to offline fallbacks and are labelled as such.

Tests: `cd backend && python -m pytest -q` (13 scheduler tests).

## How it covers the brief

| Requirement | Where |
|---|---|
| Enter subjects & topics | Setup → Subjects (difficulty, est. hours, status per topic); ✨ *Suggest topics (AI)* |
| Add examination dates | Exam date per subject |
| Enter available study hours | Hours per weekday + busy-day exceptions, daily start time, session length |
| Generate personalised timetable | **Generate my timetable** → `/api/plan` |
| Prioritise important / pending topics | Subject priority 1–5 × deadline pressure; pending/in-progress topics first, hard topics first; done topics skipped |
| View & manage schedules | Daily / Weekly / Subjects views, tick off or skip sessions, **Replan from today**, edit setup, print |
| Demo: student details + timetable | The plan page header shows the student summary above the timetable |

## How the planning works (`backend/scheduler.py`)

1. Each topic becomes a workload: `est_hours`, or from difficulty (Easy 1.5h · Medium 2.5h · Hard 4h).
   *In progress* counts as half done, *Done* is skipped, and hours ticked off in sessions are subtracted.
2. A **revision block** (≈15% of the subject's hours, 1–4h) is reserved on the eve of each exam.
3. For each day, each subject gets a **paced share** of its remaining work (spread evenly up to its exam, +25% buffer
   so it finishes early). Shares go out in order of `priority weight × pressure`, where pressure = hours left ÷ hours available before the exam.
   If time is tight, pacing is dropped and the most urgent subject takes all available time. Max 2 sessions per subject per day, to mix subjects.
4. Exam days are half-load. Sessions get clock times from the daily start time with 15-min breaks.
5. If a subject can't fit, the plan **warns** with the missing hours, the extra time per day needed, and which topics won't be covered.

The LLM never does the date or hour arithmetic, so the timetable always respects the student's real limits.

## AI features (Groq, `backend/ai.py`)

| Feature | Endpoint | Fallback without a key |
|---|---|---|
| **Quick setup**: free text ("Maths exam Jan 12: calculus, matrices… 3h on weekdays") → filled form | `POST /api/ai/parse` | regex parser for dates, hours, topics |
| **Suggest topics** for a subject (uses pasted syllabus if given), with difficulty + hours | `POST /api/ai/topics` | syllabus splitting or a built-in topic bank |
| **AI coach**: overview, what to focus on first, risks, tailored tips, focus for the next days | `POST /api/ai/coach` | rule-based summary |

All responses are requested in JSON mode and validated with Pydantic before use.

## API

`GET /api/health` · `GET/DELETE /api/state` · `POST /api/plan` · `PATCH /api/sessions/{id}` · `POST /api/replan` ·
`POST /api/ai/parse` · `POST /api/ai/topics` · `POST /api/ai/coach` (interactive docs at `/docs`)

## Demo script (≈3 min)

1. **Quick setup**: paste a description in the AI box → *Fill form with AI*. Or click *Load sample student*.
2. Show the entered details: student, hours per weekday, a busy day, subjects with priorities, exam dates, topic statuses.
3. Click ✨ *Suggest topics* on a subject to show AI topic generation.
4. **Generate** → the student summary plus the **Daily** plan (timed sessions, revision before exams, exam-day badges).
5. Switch to **Weekly** (calendar grid) and **Subjects** (progress, countdown, planned vs needed).
6. Tick off a session → progress updates. Click **Replan from today** to roll unfinished work forward.
7. Click **🤖 AI coach** for personalised advice. Optional: cut hours to 1/day and regenerate to show shortfall warnings.

## Layout

```
backend/   main.py (API + static) · scheduler.py · models.py · ai.py · groq_client.py · storage.py · tests/
frontend/  index.html · styles.css · app.js   (vanilla JS, no build)
data/      state.json (created at runtime)
```
