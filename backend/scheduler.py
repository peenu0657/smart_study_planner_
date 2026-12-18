"""Deterministic study-plan generator.

All arithmetic is done in integer quarter-hours so daily limits are exact.
Pure functions only: no I/O, no AI. The LLM never touches dates or hours.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from models import WEEKDAYS, DayPlan, Plan, Profile, Session, Subject, SubjectStat, Topic, new_id

Q = 4                     # quarter-hours per hour
MIN_SESSION_Q = 2         # never schedule less than 30 minutes
BREAK_MIN = 15            # break between sessions
MAX_SESSIONS_PER_SUBJECT_PER_DAY = 2
DEFAULT_HOURS = {1: 1.5, 2: 2.5, 3: 4.0}
REVISION_SHARE = 0.15
REVISION_LOOKBACK_DAYS = 3
PACING_BUFFER = 1.25      # plan 25% faster than strictly needed, to finish before the exam

PALETTE = ["#4f46e5", "#0891b2", "#16a34a", "#ea580c", "#db2777", "#7c3aed", "#ca8a04", "#dc2626"]


# ---------------------------------------------------------------- helpers
def _need_q(hours: float) -> int:
    """Round a workload UP to whole 30-minute blocks, in quarter-hours."""
    if hours <= 0:
        return 0
    q = math.ceil(hours * Q - 1e-9)
    return q + (q % 2)


def _cap_q(hours: float) -> int:
    """Round a capacity DOWN to quarter-hours."""
    return max(0, math.floor(hours * Q + 1e-9))


def _h(q: int) -> float:
    return q / Q


def topic_base_hours(t: Topic) -> float:
    return float(t.est_hours) if t.est_hours else DEFAULT_HOURS.get(t.difficulty, 2.5)


def topic_effective_hours(t: Topic) -> float:
    """Workload the student declared: in-progress topics count as half done."""
    if t.status == "done":
        return 0.0
    base = topic_base_hours(t)
    return base * 0.5 if t.status == "in_progress" else base


def topic_remaining_hours(t: Topic) -> float:
    return max(0.0, topic_effective_hours(t) - t.done_hours)


def revision_total_hours(s: Subject) -> float:
    total = sum(topic_base_hours(t) for t in s.topics)
    return min(4.0, max(1.0, round(total * REVISION_SHARE * 2) / 2))


def revision_remaining_hours(s: Subject) -> float:
    return max(0.0, revision_total_hours(s) - s.revision_done_hours)


def assign_colors(profile: Profile) -> None:
    for i, s in enumerate(profile.subjects):
        if not s.color:
            s.color = PALETTE[i % len(PALETTE)]


@dataclass
class _Chunk:
    topic_id: str
    topic_name: str
    q: int


def _topic_order(t: Topic, idx: int):
    started = t.status == "in_progress" or t.done_hours > 0
    # started topics first (finish what you began), then hard topics first, then input order
    return (0 if started else 1, -t.difficulty, idx)


def _chunks_for(subject: Subject, session_q: int) -> list[_Chunk]:
    chunks: list[_Chunk] = []
    ordered = sorted(enumerate(subject.topics), key=lambda p: _topic_order(p[1], p[0]))
    for _, t in ordered:
        rem = _need_q(topic_remaining_hours(t))
        while rem > 0:
            take = min(session_q, rem)
            if rem - take < MIN_SESSION_Q:   # avoid a dangling 15-min tail
                take = rem
            chunks.append(_Chunk(t.id, t.name, take))
            rem -= take
    return chunks


def _fmt(minutes: int) -> str:
    minutes %= 24 * 60
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _assign_times(sessions: list[Session], start_time: str) -> None:
    h, m = start_time.split(":")
    cursor = int(h) * 60 + int(m)
    for s in sessions:
        dur = round(s.hours * 60)
        s.start, s.end = _fmt(cursor), _fmt(cursor + dur)
        cursor += dur + BREAK_MIN


def _merge_adjacent(sessions: list[Session]) -> list[Session]:
    out: list[Session] = []
    for s in sessions:
        prev = out[-1] if out else None
        if (prev and prev.status == "planned" and s.status == "planned" and prev.kind == s.kind
                and prev.subject_id == s.subject_id and prev.topic_id == s.topic_id):
            prev.hours += s.hours
        else:
            out.append(s)
    return out


# ---------------------------------------------------------------- planner
def generate_plan(
    profile: Profile,
    start: Optional[date] = None,
    used_first_day_hours: float = 0.0,
    keep_first_day_sessions: Optional[list[Session]] = None,
    history_days: Optional[list[DayPlan]] = None,
) -> Plan:
    """Build a timetable from `start` (default: profile.start_date) up to the last exam."""
    assign_colors(profile)
    start = start or profile.start_date
    session_q = _need_q(profile.session_hours)
    warnings: list[str] = []

    subjects = [s for s in profile.subjects if s.exam_date > start]
    for s in profile.subjects:
        if s.exam_date <= start:
            warnings.append(f"{s.name}: exam date {s.exam_date:%d %b %Y} is not after {start:%d %b %Y}, so it was left out.")
    if not subjects:
        warnings.append("No upcoming exams to plan for. Add subjects with exam dates after the start date.")
        days = list(history_days or [])
        return Plan(start_date=days[0].date if days else start, end_date=start, days=days, warnings=warnings)

    end = max(s.exam_date for s in subjects)
    all_days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    exam_days: dict[date, list[str]] = defaultdict(list)
    for s in profile.subjects:
        exam_days[s.exam_date].append(s.name)

    # Daily capacity (quarter-hours). Exam days are lighter: half the usual time.
    capacity: dict[date, int] = {}
    for d in all_days:
        c = _cap_q(profile.availability.hours_on(d))
        if exam_days.get(d):
            c //= 2
        if d == start:
            c = max(0, c - _cap_q(used_first_day_hours))
        capacity[d] = c
    free = dict(capacity)
    day_sessions: dict[date, list[Session]] = defaultdict(list)

    # 1) Reserve revision right before each exam (walk back a few days if the eve is full).
    rev_unplaced: dict[str, int] = {}
    for s in sorted(subjects, key=lambda x: x.exam_date):
        need = _need_q(revision_remaining_hours(s))
        d = s.exam_date - timedelta(days=1)
        steps = 0
        while need > 0 and d >= start and steps < REVISION_LOOKBACK_DAYS:
            take = min(need, free[d])
            if take >= MIN_SESSION_Q or (take > 0 and take == need):
                day_sessions[d].append(Session(
                    id=new_id(), date=d, subject_id=s.id, subject_name=s.name, topic_id=None,
                    topic_name=f"Revision: {s.name}", kind="revision", hours=_h(take)))
                free[d] -= take
                need -= take
            d -= timedelta(days=1)
            steps += 1
        rev_unplaced[s.id] = need

    # 2) Greedy, urgency-first allocation of study chunks.
    chunks = {s.id: _chunks_for(s, session_q) for s in subjects}
    needed_q = {s.id: sum(c.q for c in chunks[s.id]) for s in subjects}
    planned_q: dict[str, int] = defaultdict(int)
    by_id = {s.id: s for s in subjects}
    weight = {s.id: 0.6 + 0.2 * s.priority for s in subjects}

    def remaining(sid: str) -> int:
        return sum(c.q for c in chunks[sid])

    credit: dict[str, float] = defaultdict(float)   # paced share not yet scheduled
    for i, d in enumerate(all_days):
        per_subject_today: dict[str, int] = defaultdict(int)
        eligible = [sid for sid, cs in chunks.items() if cs and by_id[sid].exam_date > d]
        # Daily quota per subject: spread the remaining work evenly over the days left
        # (+25% buffer so it finishes early). Small shares accumulate as credit until they
        # make a 1h block. If time is tight, no quota: take all we can.
        quota: dict[str, int] = {}
        tight: dict[str, bool] = {}
        pressure: dict[str, float] = {}
        for sid in eligible:
            exam = by_id[sid].exam_date
            window = sum(free[x] for x in all_days[i:(exam - start).days])
            rem = remaining(sid)
            competing = sum(remaining(o) for o in eligible if o != sid and by_id[o].exam_date <= exam)
            pressure[sid] = rem / max(window, 1)
            tight[sid] = (rem + competing) / max(window, 1) >= 0.85
            if tight[sid] or window == 0:
                quota[sid] = rem
            elif free[d] > 0:
                credit[sid] += rem * free[d] / window * PACING_BUFFER
                block = min(rem, 2 * MIN_SESSION_Q)
                quota[sid] = min(rem, int(credit[sid] // 2) * 2) if credit[sid] >= block else 0
            else:
                quota[sid] = 0

        while free[d] >= MIN_SESSION_Q:
            pool = [sid for sid in eligible if chunks[sid] and quota[sid] > 0]
            if not pool:
                break
            uncapped = [sid for sid in pool
                        if per_subject_today[sid] < MAX_SESSIONS_PER_SUBJECT_PER_DAY or tight[sid]]
            pool = uncapped or pool
            sid = max(pool, key=lambda x: (weight[x] * pressure[x], -by_id[x].exam_date.toordinal()))

            head = chunks[sid][0]
            q_left = quota[sid] + (quota[sid] % 2)
            take = min(head.q, free[d], max(q_left, MIN_SESSION_Q))
            if take < head.q and take < MIN_SESSION_Q:
                break
            if head.q - take and head.q - take < MIN_SESSION_Q:   # don't leave a 15-min crumb
                take = head.q - MIN_SESSION_Q
                if take < MIN_SESSION_Q:
                    break
            s = by_id[sid]
            day_sessions[d].append(Session(
                id=new_id(), date=d, subject_id=sid, subject_name=s.name, topic_id=head.topic_id,
                topic_name=head.topic_name, kind="study", hours=_h(take)))
            head.q -= take
            if head.q == 0:
                chunks[sid].pop(0)
            free[d] -= take
            planned_q[sid] += take
            quota[sid] -= take
            credit[sid] = max(0.0, credit[sid] - take)
            per_subject_today[sid] += 1

    # 3) Assemble days: kept sessions first, then revision (exam is near), then study.
    days: list[DayPlan] = list(history_days or [])
    total_planned = 0.0
    for d in all_days:
        kept = list(keep_first_day_sessions or []) if d == start else []
        sess = day_sessions.get(d, [])
        ordered = kept + [x for x in sess if x.kind == "revision"] + [x for x in sess if x.kind == "study"]
        ordered = _merge_adjacent(ordered)
        _assign_times(ordered, profile.start_time)
        planned_today = sum(x.hours for x in ordered)
        total_planned += sum(x.hours for x in ordered if x.status == "planned")
        days.append(DayPlan(
            date=d, weekday=WEEKDAYS[d.weekday()], capacity=_h(_cap_q(profile.availability.hours_on(d))),
            total_hours=planned_today, sessions=ordered, exams=exam_days.get(d, [])))

    # 4) Per-subject stats and feasibility warnings.
    stats: list[SubjectStat] = []
    for s in sorted(subjects, key=lambda x: x.exam_date):
        rev_need = _need_q(revision_remaining_hours(s))
        need = needed_q[s.id] + rev_need
        planned = planned_q[s.id] + (rev_need - rev_unplaced[s.id])
        short = need - planned
        dropped = []
        for c in chunks[s.id]:
            if c.topic_name not in dropped:
                dropped.append(c.topic_name)
        completed = sum(t.done_hours for t in s.topics) + s.revision_done_hours
        total = sum(topic_effective_hours(t) for t in s.topics) + revision_total_hours(s)
        stats.append(SubjectStat(
            subject_id=s.id, name=s.name, color=s.color, exam_date=s.exam_date, priority=s.priority,
            needed_hours=_h(need), planned_hours=_h(planned), completed_hours=round(completed, 2),
            total_hours=round(total, 2), shortfall=_h(short), days_left=(s.exam_date - start).days,
            dropped_topics=dropped))
        if short > 0:
            study_days = max(1, sum(1 for d in all_days if d < s.exam_date))
            per_day = math.ceil(_h(short) / study_days * 2) / 2
            msg = (f"{s.name}: {_h(short):g}h short before the exam on {s.exam_date:%d %b}. "
                   f"Add about {per_day:g}h/day")
            if dropped:
                msg += f", or these topics won't be fully covered: {', '.join(dropped[:4])}"
                if len(dropped) > 4:
                    msg += f" (+{len(dropped) - 4} more)"
            if rev_unplaced[s.id]:
                msg += ". No room for the full revision block before the exam"
            warnings.append(msg + ".")

    if sum(capacity.values()) == 0:
        warnings.append("You have 0 study hours available in this period. Increase your available hours.")

    plan_start = days[0].date if days else start
    return Plan(start_date=plan_start, end_date=end, days=days, subject_stats=stats,
                warnings=warnings, total_planned_hours=round(total_planned, 2))


# ---------------------------------------------------------------- manage
def find_session(plan: Plan, session_id: str) -> Optional[Session]:
    for d in plan.days:
        for s in d.sessions:
            if s.id == session_id:
                return s
    return None


def apply_session_status(profile: Profile, plan: Plan, session_id: str, status: str) -> Session:
    """Mark a session done/skipped/planned and roll its hours into topic progress."""
    sess = find_session(plan, session_id)
    if sess is None:
        raise KeyError(session_id)
    old = sess.status
    delta = 0.0
    if old != "done" and status == "done":
        delta = sess.hours
    elif old == "done" and status != "done":
        delta = -sess.hours
    sess.status = status  # type: ignore[assignment]

    subject = next((s for s in profile.subjects if s.id == sess.subject_id), None)
    if subject is not None and delta:
        if sess.kind == "revision":
            subject.revision_done_hours = max(0.0, subject.revision_done_hours + delta)
        else:
            topic = next((t for t in subject.topics if t.id == sess.topic_id), None)
            if topic is not None:
                if delta > 0 and topic.status == "done":
                    pass
                else:
                    topic.done_hours = max(0.0, topic.done_hours + delta)
                    if topic.status != "done" and topic_remaining_hours(topic) <= 1e-9:
                        topic.status = "done"
                    elif topic.status == "done" and delta < 0 and topic.done_hours < topic_base_hours(topic):
                        topic.status = "pending"
    _refresh_stats(profile, plan)
    return sess


def _refresh_stats(profile: Profile, plan: Plan) -> None:
    by_id = {s.id: s for s in profile.subjects}
    for st in plan.subject_stats:
        s = by_id.get(st.subject_id)
        if s:
            st.completed_hours = round(sum(t.done_hours for t in s.topics) + s.revision_done_hours, 2)


def replan(profile: Profile, old: Optional[Plan], today: date) -> Plan:
    """Rebuild from today with the remaining work; past days stay as history."""
    start = max(today, profile.start_date)
    history: list[DayPlan] = []
    kept: list[Session] = []
    if old is not None:
        history = [d for d in old.days if d.date < start]
        for d in old.days:
            if d.date == start:
                kept = [s for s in d.sessions if s.status == "done"]
    used = sum(s.hours for s in kept)
    return generate_plan(profile, start=start, used_first_day_hours=used,
                         keep_first_day_sessions=kept, history_days=history)
