"""Smart Study Planner: FastAPI backend + static frontend.

Run from this folder:  uvicorn main:app --reload --port 8000
"""
from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Literal, Optional

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

import ai  # noqa: E402
import groq_client  # noqa: E402
import scheduler  # noqa: E402
from models import Plan, Profile, State  # noqa: E402
from storage import clear_state, load_state, save_state  # noqa: E402

logging.basicConfig(level=logging.INFO)
app = FastAPI(title="Smart Study Planner", version="1.0")
FRONTEND = ROOT / "frontend"


# ------------------------------------------------------------------ requests
class SessionUpdate(BaseModel):
    status: Literal["planned", "done", "skipped"]


class ReplanRequest(BaseModel):
    today: Optional[date] = None


class ParseRequest(BaseModel):
    text: str = Field(..., min_length=3, max_length=5000)
    today: Optional[date] = None


class TopicsRequest(BaseModel):
    subject: str = Field(..., min_length=1, max_length=100)
    syllabus: str = Field("", max_length=4000)
    level: str = Field("", max_length=100)


class CoachRequest(BaseModel):
    today: Optional[date] = None


# ------------------------------------------------------------------ helpers
def _validate_profile(p: Profile) -> None:
    if not p.subjects:
        raise HTTPException(422, "Add at least one subject.")
    names = [s.name.strip().lower() for s in p.subjects]
    if len(set(names)) != len(names):
        raise HTTPException(422, "Subject names must be unique.")
    for s in p.subjects:
        if not s.name.strip():
            raise HTTPException(422, "Every subject needs a name.")
        if not s.topics:
            raise HTTPException(422, f"Add at least one topic to {s.name}.")
    if sum(p.availability.weekday_hours) == 0 and not any(p.availability.overrides.values()):
        raise HTTPException(422, "Enter at least some available study hours.")


def _require_state() -> State:
    st = load_state()
    if st.profile is None or st.plan is None:
        raise HTTPException(404, "No plan yet. Generate a timetable first.")
    return st


# ------------------------------------------------------------------ API
@app.get("/api/health")
async def health(check: bool = False):
    out = {"status": "ok", "groq_configured": groq_client.is_configured(), "model": groq_client.model_name()}
    if check:
        out["groq_check"] = await groq_client.check_model()
    return out


@app.get("/api/state", response_model=State)
def get_state():
    return load_state()


@app.delete("/api/state")
def reset_state():
    clear_state()
    return {"ok": True}


@app.post("/api/plan", response_model=State)
def create_plan(profile: Profile):
    _validate_profile(profile)
    plan = scheduler.generate_plan(profile)
    state = State(profile=profile, plan=plan)
    save_state(state)
    return state


@app.patch("/api/sessions/{session_id}", response_model=State)
def update_session(session_id: str, body: SessionUpdate):
    st = _require_state()
    try:
        scheduler.apply_session_status(st.profile, st.plan, session_id, body.status)
    except KeyError:
        raise HTTPException(404, "Session not found.") from None
    save_state(st)
    return st


@app.post("/api/replan", response_model=State)
def replan(body: ReplanRequest | None = None):
    st = _require_state()
    today = (body.today if body and body.today else None) or date.today()
    st.plan = scheduler.replan(st.profile, st.plan, today)
    save_state(st)
    return st


@app.post("/api/ai/parse")
async def ai_parse(body: ParseRequest):
    return await ai.parse_intake(body.text, body.today or date.today())


@app.post("/api/ai/topics")
async def ai_topics(body: TopicsRequest):
    return await ai.suggest_topics(body.subject, body.syllabus, body.level)


@app.post("/api/ai/coach")
async def ai_coach(body: CoachRequest | None = None):
    st = _require_state()
    today = (body.today if body and body.today else None) or date.today()
    plan: Plan = st.plan
    return await ai.coach(st.profile, plan, max(today, plan.start_date))


# ------------------------------------------------------------------ frontend
@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONTEND / "index.html")


app.mount("/", StaticFiles(directory=FRONTEND), name="frontend")
