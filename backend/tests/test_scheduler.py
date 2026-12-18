import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from models import Availability, Profile, Subject, Topic  # noqa: E402
from scheduler import apply_session_status, generate_plan, replan  # noqa: E402

START = date(2027, 1, 4)  # a Monday


def _profile(hours=3.0, subjects=None, **kw):
    return Profile(
        student_name="Test",
        start_date=START,
        availability=Availability(weekday_hours=[hours] * 7),
        subjects=subjects or [],
        **kw,
    )


def _subject(name, days_out, topics, priority=3):
    return Subject(name=name, exam_date=START + timedelta(days=days_out), priority=priority,
                   topics=[Topic(name=n, difficulty=d) for n, d in topics])


def _sample():
    return _profile(subjects=[
        _subject("Maths", 7, [("Calculus", 3), ("Algebra", 2), ("Probability", 2)], priority=5),
        _subject("Physics", 12, [("Mechanics", 3), ("Optics", 2), ("Waves", 1)], priority=4),
        _subject("English", 18, [("Poetry", 1), ("Grammar", 1), ("Essay", 2)], priority=2),
    ])


def _sessions(plan):
    return [s for d in plan.days for s in d.sessions]


def test_no_day_exceeds_available_hours():
    p = _sample()
    plan = generate_plan(p)
    for d in plan.days:
        assert d.total_hours <= p.availability.hours_on(d.date) + 1e-9, d


def test_nothing_scheduled_on_or_after_exam():
    p = _sample()
    plan = generate_plan(p)
    exams = {s.id: s.exam_date for s in p.subjects}
    for s in _sessions(plan):
        assert s.date < exams[s.subject_id]


def test_revision_on_eve_of_each_exam():
    p = _sample()
    plan = generate_plan(p)
    for subj in p.subjects:
        eve = subj.exam_date - timedelta(days=1)
        revs = [s for s in _sessions(plan) if s.kind == "revision" and s.subject_id == subj.id]
        assert revs, f"no revision for {subj.name}"
        assert any(s.date == eve for s in revs)


def test_done_topics_excluded():
    p = _sample()
    p.subjects[0].topics[0].status = "done"
    plan = generate_plan(p)
    calc_id = p.subjects[0].topics[0].id
    assert not [s for s in _sessions(plan) if s.topic_id == calc_id]


def test_all_work_planned_when_capacity_is_enough():
    p = _sample()
    plan = generate_plan(p)
    assert all(st.shortfall == 0 for st in plan.subject_stats), plan.warnings
    assert not plan.warnings


def test_closer_exam_gets_hours_first():
    p = _sample()
    plan = generate_plan(p)
    first_day = plan.days[0]
    maths_id = p.subjects[0].id
    assert first_day.sessions[0].subject_id == maths_id


def test_higher_priority_wins_when_capacity_is_short():
    hi = _subject("Hi", 5, [("A", 3), ("B", 3), ("C", 3)], priority=5)
    lo = _subject("Lo", 5, [("X", 3), ("Y", 3), ("Z", 3)], priority=1)
    p = _profile(hours=2, subjects=[lo, hi])
    plan = generate_plan(p)
    st = {s.name: s for s in plan.subject_stats}
    assert st["Hi"].planned_hours > st["Lo"].planned_hours


def test_shortfall_warning_when_capacity_too_small():
    p = _profile(hours=1, subjects=[_subject("Chem", 3, [("Organic", 3), ("Inorganic", 3), ("Physical", 3)])])
    plan = generate_plan(p)
    assert plan.subject_stats[0].shortfall > 0
    assert any("short" in w for w in plan.warnings)
    assert plan.subject_stats[0].dropped_topics


def test_exam_before_start_is_skipped_with_warning():
    p = _profile(subjects=[_subject("Old", 0, [("T", 1)])])
    plan = generate_plan(p)
    assert not _sessions(plan)
    assert plan.warnings


def test_zero_hour_days_and_overrides_respected():
    p = _sample()
    p.availability.weekday_hours = [3, 3, 3, 3, 3, 0, 0]
    p.availability.overrides = {(START + timedelta(days=1)).isoformat(): 0}
    plan = generate_plan(p)
    for d in plan.days:
        if d.date.weekday() >= 5 or d.date == START + timedelta(days=1):
            assert not d.sessions


def test_session_times_are_sequential_with_breaks():
    p = _sample()
    plan = generate_plan(p)
    d = next(d for d in plan.days if len(d.sessions) >= 2)
    assert d.sessions[0].start == "17:00"
    assert d.sessions[1].start > d.sessions[0].end


def test_marking_done_updates_progress_and_replan_carries_rest():
    p = _sample()
    plan = generate_plan(p)
    first = plan.days[0].sessions[0]
    apply_session_status(p, plan, first.id, "done")
    topic = next(t for s in p.subjects for t in s.topics if t.id == first.topic_id)
    assert topic.done_hours == first.hours

    before = next(st for st in plan.subject_stats if st.subject_id == first.subject_id).needed_hours
    # Day 1: skip everything else, replan on day 2.
    new = replan(p, plan, START + timedelta(days=1))
    assert new.days[0].date == START                      # history kept
    assert all(s.date >= START + timedelta(days=1) for d in new.days[1:] for s in d.sessions)
    after = next(st for st in new.subject_stats if st.subject_id == first.subject_id).needed_hours
    assert after == before - first.hours                  # only the done work disappeared


def test_unmark_reverts_progress():
    p = _sample()
    plan = generate_plan(p)
    s = plan.days[0].sessions[0]
    apply_session_status(p, plan, s.id, "done")
    apply_session_status(p, plan, s.id, "planned")
    topic = next(t for sub in p.subjects for t in sub.topics if t.id == s.topic_id)
    assert topic.done_hours == 0
