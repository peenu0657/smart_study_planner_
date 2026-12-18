"""The three AI features (Groq), each with a deterministic fallback.

Every LLM response is validated; if Groq is unavailable or returns junk the
fallback result is returned with source="fallback" so the demo never breaks.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator

import groq_client
from models import WEEKDAYS, Plan, Profile

# ------------------------------------------------------------------ schemas
class TopicDraft(BaseModel):
    name: str
    difficulty: int = 2
    est_hours: Optional[float] = None

    @field_validator("difficulty", mode="before")
    @classmethod
    def _clamp_diff(cls, v: Any) -> int:
        try:
            return min(3, max(1, int(round(float(v)))))
        except (TypeError, ValueError):
            return 2

    @field_validator("est_hours", mode="before")
    @classmethod
    def _clamp_hours(cls, v: Any) -> Optional[float]:
        try:
            h = float(v)
        except (TypeError, ValueError):
            return None
        return min(20.0, max(0.5, round(h * 2) / 2)) if h > 0 else None


class SubjectDraft(BaseModel):
    name: str
    exam_date: date
    priority: int = 3
    topics: list[TopicDraft] = Field(default_factory=list)

    @field_validator("priority", mode="before")
    @classmethod
    def _clamp_pri(cls, v: Any) -> int:
        try:
            return min(5, max(1, int(round(float(v)))))
        except (TypeError, ValueError):
            return 3


class ProfileDraft(BaseModel):
    student_name: Optional[str] = None
    course: Optional[str] = None
    weekday_hours: Optional[list[float]] = None
    start_time: Optional[str] = None
    subjects: list[SubjectDraft] = Field(default_factory=list)

    @field_validator("weekday_hours", mode="before")
    @classmethod
    def _seven(cls, v: Any) -> Optional[list[float]]:
        if not isinstance(v, list) or len(v) != 7:
            return None
        try:
            return [min(16.0, max(0.0, float(x))) for x in v]
        except (TypeError, ValueError):
            return None

    @field_validator("start_time", mode="before")
    @classmethod
    def _hhmm(cls, v: Any) -> Optional[str]:
        if isinstance(v, str) and re.fullmatch(r"\d{1,2}:\d{2}", v.strip()):
            h, m = v.strip().split(":")
            if 0 <= int(h) < 24 and 0 <= int(m) < 60:
                return f"{int(h):02d}:{m}"
        return None


class CoachReport(BaseModel):
    overview: str
    priorities: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    tips: list[str] = Field(default_factory=list)
    daily_focus: list[dict[str, str]] = Field(default_factory=list)


def _result(source: str, data: Any, error: Optional[str] = None) -> dict[str, Any]:
    out = {"source": source, "model": groq_client.model_name() if source == "groq" else None, "data": data}
    if error:
        out["error"] = error
    return out


# ------------------------------------------------------------------ 1. parse free text
PARSE_SYSTEM = """You turn a student's free-text description of their exams and schedule into JSON for a study planner.
Return ONLY a JSON object with this shape:
{
  "student_name": string | null,
  "course": string | null,
  "weekday_hours": [Mon, Tue, Wed, Thu, Fri, Sat, Sun] numbers of study hours per day | null,
  "start_time": "HH:MM" preferred daily study start | null,
  "subjects": [
    {"name": string, "exam_date": "YYYY-MM-DD", "priority": 1-5 (5 = most important or weakest subject),
     "topics": [{"name": string, "difficulty": 1-3 (1 easy, 3 hard), "est_hours": number | null}]}
  ]
}
Rules: resolve relative dates ("next Friday", "in 2 weeks", "Jan 10") against TODAY and always pick a future date.
If the student says a subject is hard/weak/important, raise its priority and topic difficulty.
Default difficulty is 2 and default priority is 3: use 1 only if the student says something is easy (or it is clearly basic).
If they list no topics for a subject, return an empty topics list. Use null for anything not mentioned. Never invent exams."""


async def parse_intake(text: str, today: date) -> dict[str, Any]:
    user = f"TODAY is {today.isoformat()} ({WEEKDAYS[today.weekday()]}).\n\nStudent text:\n{text.strip()}"
    try:
        raw = await groq_client.chat_json(PARSE_SYSTEM, user, temperature=0.1)
        draft = _validate_profile_draft(raw, today)
        if draft.subjects or draft.weekday_hours:
            return _result("groq", draft.model_dump(mode="json"))
        error = "AI found no subjects in the text"
    except (groq_client.GroqError, ValidationError, ValueError) as exc:
        error = str(exc)
    return _result("fallback", _fallback_parse(text, today).model_dump(mode="json"), error)


def _validate_profile_draft(raw: dict[str, Any], today: date) -> ProfileDraft:
    subjects = []
    for s in raw.get("subjects") or []:
        try:
            sd = SubjectDraft.model_validate(s)
        except ValidationError:
            continue  # skip subjects with no usable exam date
        if sd.exam_date > today and sd.name.strip():
            sd.topics = [t for t in sd.topics if t.name.strip()][:25]
            subjects.append(sd)
    raw = {**raw, "subjects": []}
    draft = ProfileDraft.model_validate(raw)
    draft.subjects = subjects
    return draft


_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"


def _future(today: date, month: int, day: int, year: Optional[int] = None) -> Optional[date]:
    try:
        if year:
            return date(year, month, day)
        d = date(today.year, month, day)
        return d if d > today else date(today.year + 1, month, day)
    except ValueError:
        return None


def _find_date(seg: str, today: date) -> tuple[Optional[date], Optional[re.Match]]:
    s = seg.lower()
    patterns = [
        (r"(\d{4})-(\d{1,2})-(\d{1,2})", lambda m: _future(today, int(m[2]), int(m[3]), int(m[1]))),
        (r"(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})",
         lambda m: _future(today, int(m[2]), int(m[1]), int(m[3]) + (2000 if len(m[3]) == 2 else 0))),
        (r"(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MON + r"(?:\s+(\d{4}))?",
         lambda m: _future(today, _MONTHS[m[2]], int(m[1]), int(m[3]) if m[3] else None)),
        (_MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?",
         lambda m: _future(today, _MONTHS[m[1]], int(m[2]), int(m[3]) if m[3] else None)),
        (r"in\s+(\d+)\s+weeks?", lambda m: today + timedelta(weeks=int(m[1]))),
        (r"in\s+(\d+)\s+days?", lambda m: today + timedelta(days=int(m[1]))),
    ]
    for pat, fn in patterns:
        m = re.search(pat, s)
        if m:
            return fn(m), m
    return None, None


_FILLER = r"\b(i|have|has|my|a|an|the|exam|exams|test|final|finals|paper|is|on|at|due|and|also|then|by)\b"


def _fallback_parse(text: str, today: date) -> ProfileDraft:
    draft = ProfileDraft(subjects=[])
    nm = re.search(r"\b(?i:i'?m|i am|my name is|this is)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)", text)
    if nm:
        draft.student_name = nm.group(1)
    hard_words = {w.lower() for w in re.findall(r"(\w[\w ]*?)\s+(?:is|are)\s+(?:very\s+)?(?:hard|difficult|tough|weak)", text, re.I)}
    segments = [s.strip() for s in re.split(r"[\n;]|\.\s", text) if s.strip()]
    weekday_h: Optional[float] = None
    weekend_h: Optional[float] = None
    for seg in segments:
        low = seg.lower()
        hm = re.search(r"(\d+(?:\.\d+)?)\s*(?:h\b|hrs?\b|hours?\b)", low)
        exam_date, dm = _find_date(seg, today)
        if hm and not exam_date:
            hours = float(hm.group(1))
            if "weekend" in low or "saturday" in low or "sunday" in low:
                weekend_h = hours
            else:
                weekday_h = hours
            if "weekend" in low and "weekday" in low:
                nums = re.findall(r"(\d+(?:\.\d+)?)\s*(?:h\b|hrs?\b|hours?\b)", low)
                if len(nums) >= 2:
                    weekday_h, weekend_h = float(nums[0]), float(nums[1])
            continue
        if not exam_date or not dm or exam_date <= today:
            continue
        head, _, tail = seg.partition(":")
        name_src = head if tail else seg[: dm.start()]
        name_src = re.sub(r"\d.*$", "", re.sub(_MON + r".*$", "", name_src, flags=re.I))
        name = re.sub(_FILLER, " ", name_src, flags=re.I)
        name = re.sub(r"[^A-Za-z&+ ]", " ", name)
        name = " ".join(name.split()).title() or f"Subject {len(draft.subjects) + 1}"
        topics: list[TopicDraft] = []
        if tail:
            tail_clean = tail[: dm.start() - len(head) - 1] if dm.start() > len(head) else tail
            for t in re.split(r",|\band\b", tail_clean):
                t = re.sub(r"\(.*?\)", "", t).strip(" .-")
                if t and not re.search(r"\d{1,2}\s*" + _MON, t.lower()):
                    hard = "hard" in t.lower() or any(t.lower() in w or w.endswith(t.lower()) for w in hard_words)
                    topics.append(TopicDraft(name=t[:60].capitalize(), difficulty=3 if hard else 2))
        priority = 5 if re.search(r"weak|hard|difficult|important", low) else 3
        draft.subjects.append(SubjectDraft(name=name, exam_date=exam_date, priority=priority, topics=topics))
    if weekday_h is not None or weekend_h is not None:
        wd = weekday_h if weekday_h is not None else 3.0
        we = weekend_h if weekend_h is not None else wd
        draft.weekday_hours = [wd] * 5 + [we] * 2
    return draft


# ------------------------------------------------------------------ 2. suggest topics
TOPICS_SYSTEM = """You are an expert teacher helping a student plan exam preparation.
Given a subject (and optionally a syllabus or level), list the main topics to study.
Return ONLY JSON: {"topics": [{"name": string, "difficulty": 1-3, "est_hours": number}]}
- 5 to 10 topics, ordered as they are usually taught, names under 6 words.
- difficulty: 1 easy, 2 medium, 3 hard for a typical student at that level.
- est_hours: realistic self-study hours to prepare that topic for the exam (0.5 to 8)."""

_BUILTIN_TOPICS = {
    "math": [("Algebra", 2), ("Functions & Graphs", 2), ("Trigonometry", 2), ("Calculus: Differentiation", 3),
             ("Calculus: Integration", 3), ("Probability", 2), ("Statistics", 1), ("Vectors", 2)],
    "physics": [("Kinematics", 2), ("Laws of Motion", 2), ("Work, Energy & Power", 2), ("Thermodynamics", 3),
                ("Waves & Sound", 2), ("Optics", 2), ("Electricity", 3), ("Magnetism", 3)],
    "chemistry": [("Atomic Structure", 1), ("Chemical Bonding", 2), ("Stoichiometry", 2), ("Thermochemistry", 3),
                  ("Equilibrium", 3), ("Organic Basics", 2), ("Redox Reactions", 2), ("Periodic Table", 1)],
    "biology": [("Cell Biology", 1), ("Genetics", 3), ("Evolution", 2), ("Human Physiology", 2),
                ("Plant Biology", 2), ("Ecology", 1), ("Biotechnology", 3)],
    "computer": [("Programming Basics", 1), ("Data Structures", 3), ("Algorithms", 3), ("Databases & SQL", 2),
                 ("Operating Systems", 2), ("Computer Networks", 2), ("OOP Concepts", 2)],
    "english": [("Grammar", 1), ("Reading Comprehension", 2), ("Essay Writing", 2), ("Poetry Analysis", 3),
                ("Prose & Drama", 2), ("Vocabulary", 1)],
    "history": [("Ancient Civilizations", 2), ("Medieval Period", 2), ("Colonialism", 2), ("World War I", 2),
                ("World War II", 3), ("Cold War", 2), ("Modern Era", 1)],
    "economics": [("Demand & Supply", 1), ("Elasticity", 2), ("Market Structures", 3), ("National Income", 2),
                  ("Money & Banking", 2), ("Fiscal & Monetary Policy", 3), ("International Trade", 2)],
}
_ALIASES = {"maths": "math", "mathematics": "math", "cs": "computer", "computer science": "computer",
            "programming": "computer", "bio": "biology", "chem": "chemistry", "econ": "economics"}


async def suggest_topics(subject: str, syllabus: str = "", level: str = "") -> dict[str, Any]:
    user = f"Subject: {subject}\nLevel: {level or 'not specified'}\nSyllabus / notes: {syllabus.strip() or 'none'}"
    try:
        raw = await groq_client.chat_json(TOPICS_SYSTEM, user, temperature=0.3)
        topics = []
        for t in raw.get("topics") or []:
            try:
                td = TopicDraft.model_validate(t)
            except ValidationError:
                continue
            if td.name.strip():
                topics.append(td.model_dump())
        if topics:
            return _result("groq", {"topics": topics[:12]})
        error = "AI returned no topics"
    except groq_client.GroqError as exc:
        error = str(exc)
    return _result("fallback", {"topics": _fallback_topics(subject, syllabus)}, error)


def _fallback_topics(subject: str, syllabus: str) -> list[dict[str, Any]]:
    if syllabus.strip():
        parts = [p.strip(" .-•*") for p in re.split(r"[\n,;]", syllabus) if p.strip(" .-•*")]
        return [{"name": p[:60], "difficulty": 2, "est_hours": None} for p in parts[:15]]
    key = subject.lower().strip()
    key = _ALIASES.get(key, key)
    for k, topics in _BUILTIN_TOPICS.items():
        if k in key:
            return [{"name": n, "difficulty": d, "est_hours": None} for n, d in topics]
    return [{"name": f"{subject} - Unit {i}", "difficulty": 2, "est_hours": None} for i in range(1, 6)]


# ------------------------------------------------------------------ 3. coach
COACH_SYSTEM = """You are a friendly, practical study coach. You receive a student's generated study plan
(computed by a scheduler: do NOT change dates or hours) and give advice.
Return ONLY JSON:
{"overview": 2-3 sentences summarising the plan and workload,
 "priorities": 3 short bullet strings: what to focus on first and why,
 "risks": 0-3 short strings about real risks you see (tight exams, shortfalls, heavy days),
 "tips": 3-4 specific study techniques matched to these subjects/topics (e.g. active recall, past papers),
 "daily_focus": [{"date": "YYYY-MM-DD", "focus": one sentence}] for the first 5 study days in the data}
Be concise and concrete; refer to the actual subjects, topics and dates.
In all text write dates in a friendly form like "Fri 25 Dec" (only the daily_focus "date" field uses YYYY-MM-DD).
"next_days" shows only the coming week; do not claim a topic is missing from the plan unless it is in uncovered_topics."""


def _plan_digest(profile: Profile, plan: Plan, today: date) -> dict[str, Any]:
    upcoming = [d for d in plan.days if d.date >= today and (d.sessions or d.exams)][:7]
    return {
        "student": profile.student_name,
        "course": profile.course,
        "today": today.isoformat(),
        "subjects": [{
            "name": s.name, "exam_date": s.exam_date.isoformat(), "priority": s.priority,
            "days_left": (s.exam_date - today).days, "hours_needed": s.needed_hours,
            "hours_planned": s.planned_hours, "hours_done": s.completed_hours, "shortfall": s.shortfall,
            "uncovered_topics": s.dropped_topics,
        } for s in plan.subject_stats],
        "warnings": plan.warnings,
        "next_days": [{
            "date": d.date.isoformat(), "exams": d.exams,
            "sessions": [f"{x.start} {x.subject_name}: {x.topic_name} ({x.hours}h)" for x in d.sessions],
        } for d in upcoming],
    }


async def coach(profile: Profile, plan: Plan, today: date) -> dict[str, Any]:
    digest = _plan_digest(profile, plan, today)
    try:
        raw = await groq_client.chat_json(COACH_SYSTEM, json.dumps(digest), temperature=0.4)
        raw["daily_focus"] = [x for x in raw.get("daily_focus") or []
                              if isinstance(x, dict) and "date" in x and "focus" in x]
        report = CoachReport.model_validate(raw)
        return _result("groq", report.model_dump())
    except (groq_client.GroqError, ValidationError) as exc:
        return _result("fallback", _fallback_coach(digest).model_dump(), str(exc))


def _fallback_coach(digest: dict[str, Any]) -> CoachReport:
    subs = sorted(digest["subjects"], key=lambda s: s["days_left"])
    total = sum(s["hours_needed"] for s in subs)
    overview = (f"{len(subs)} exam(s) ahead with about {total:g} hours of study left. "
                + (f"First up is {subs[0]['name']} in {subs[0]['days_left']} day(s)." if subs else ""))
    priorities = [f"{s['name']}: exam in {s['days_left']} days, {s['hours_needed']:g}h to cover (priority {s['priority']})."
                  for s in sorted(subs, key=lambda s: (s["days_left"], -s["priority"]))[:3]]
    risks = [f"{s['name']} is {s['shortfall']:g}h short: add time or trim topics." for s in subs if s["shortfall"] > 0]
    tips = ["Start each session by recalling yesterday's topic from memory before opening notes (active recall).",
            "Do the hard topics in your first session of the day, when you are freshest.",
            "Use the revision block on the eve of each exam for past papers, not new material.",
            "Tick off sessions as you finish them and press Replan if you fall behind."]
    focus = []
    for d in digest["next_days"][:5]:
        if d["sessions"]:
            focus.append({"date": d["date"], "focus": "Main block: " + d["sessions"][0].split(" ", 1)[1]})
    return CoachReport(overview=overview, priorities=priorities, risks=risks[:3], tips=tips, daily_focus=focus)
