"""Which punches `clockins.due` gives at an instant, without a database: the clock is the argument `now`."""
import datetime as dt

import pytest

from seeder import clock, ids
from seeder.core import clockins

CFG, MIN, DAY = "ru", dt.timedelta(minutes=1), dt.timedelta(1)
MONDAY = dt.datetime(2026, 11, 16, 4, 45, tzinfo=dt.timezone.utc)  # 08:45 in Ulyanovsk


def shift(slot="5", start=MONDAY, hours=9, grace=5, **more):
    person = str(ids.uuid("person", slot, CFG))
    return {"id": str(ids.uuid("shift", f"{slot}:{start}", CFG)), "person_id": person, "business_day": start.date(), "start_at": start,
            "end_at": start + dt.timedelta(hours=hours), "late_from": start + grace * MIN, "off": False} | more


def stored(rows, ours=True):
    return [{"shift_id": s["id"], "person_id": s["person_id"], "business_day": s["business_day"], "log_type": kind, "at": at, "ours": ours}
            for s, kind, at in rows]


def kinds(rows):
    return [kind for _, kind, _ in rows]


def test_before_inside_the_grace_and_after_the_end():
    s = shift()
    assert clockins.due([s], [], MONDAY - 13 * MIN, CFG) == []
    (row,) = clockins.due([s], [], MONDAY + 3 * MIN, CFG)
    assert row[1] == "in" and MONDAY - 12 * MIN <= row[2] <= MONDAY
    held = stored([row])
    assert clockins.due([s], held, s["end_at"] - MIN, CFG) == []
    (out,) = clockins.due([s], held, s["end_at"] + 9 * MIN, CFG)
    assert out[1] == "out" and s["end_at"] <= out[2] <= s["end_at"] + 8 * MIN
    assert clockins.due([s], held + stored([out]), s["end_at"] + DAY, CFG) == []


def test_catching_up_over_three_days_writes_each_day_once():
    """T before opening is this case too: the build clocked nobody in, and the first run starts at the day before T."""
    shifts = [shift(slot, MONDAY + i * DAY) for i in range(3) for slot in ("5", "8", "16", "22")]
    now = MONDAY + 2 * DAY + 60 * MIN
    rows = clockins.due(shifts, [], now, CFG)
    assert kinds(rows).count("in") == 12 and kinds(rows).count("out") == 8
    assert all(at <= now for _, _, at in rows) and [r[2] for r in rows] == sorted(r[2] for r in rows)
    assert clockins.due(shifts, stored(rows), now, CFG) == []
    # what a gap fills in is what running all along would have written
    held = []
    for step in range(0, (2 * 24 * 60 + 80) // 5):
        held += stored(clockins.due(shifts, held, MONDAY + (step * 5 - 17) * MIN, CFG))
    assert sorted((p["shift_id"], p["log_type"], p["at"]) for p in held) == sorted((s["id"], kind, at) for s, kind, at in rows)


def test_a_visitors_punch_is_never_added_to():
    s, now = shift(), MONDAY + 12 * 60 * MIN
    came, left = (s, "in", MONDAY), (s, "out", MONDAY + 60 * MIN)
    assert clockins.due([s], stored([came], ours=False), now, CFG) == []  # clocked in by hand: the clock-out is theirs
    assert clockins.due([s], stored([came]) + stored([left], ours=False), now, CFG) == []  # sent home early
    loose = stored([came], ours=False)
    loose[0]["shift_id"] = None  # a clock-in the product matched to no shift
    assert clockins.due([s], loose, now, CFG) == []
    assert kinds(clockins.due([s, shift("8")], loose, now, CFG)) == ["in", "out"]


def test_a_shift_called_off_or_kept_empty_gets_nothing():
    off, kept = shift(off=True), shift("28")
    assert clockins.due([off, kept], [], MONDAY + DAY, CFG, {kept["id"]}) == []


@pytest.mark.parametrize("phase", range(5))
@pytest.mark.parametrize("grace", (0, 5, 10))
def test_a_run_every_five_minutes_beats_the_no_show_scan(phase, grace):
    """Whatever minute the timer falls on, and however late the arrival drawn, the clock-in is written before the grace
    ends, with a minute to spare."""
    for slot in range(3, 30):
        for week in range(6):
            s = shift(str(slot), MONDAY + 7 * week * DAY, grace=grace)
            for run in (s["start_at"] + (phase + 5 * i - 30) * MIN for i in range(12)):
                if rows := clockins.due([s], [], run, CFG):
                    break
            assert kinds(rows) == ["in"] and rows[0][2] <= run <= s["late_from"] - MIN


@pytest.mark.parametrize("cfg", ["ru", "en"])
def test_a_person_or_two_a_week_is_late(cfg):
    people = [str(ids.uuid("person", str(n), cfg)) for n in range(3, 30)]
    shifts = [shift(start=MONDAY + i * DAY, id=f"{p}:{i}", person_id=p) for p in people for i in range(140) if (MONDAY + i * DAY).weekday() < 5]
    late = clockins.late_shifts(shifts, cfg)
    weeks = [sum(1 for s in shifts if s["id"] in late and (s["business_day"] - MONDAY.date()).days // 7 == k) for k in range(20)]
    assert set(weeks) <= {1, 2}
    assert late == clockins.late_shifts(shifts, cfg)


def test_the_stories_shifts_stay_empty():
    """At the nominal T slot 20's no-show and slot 28's late shift; after closing nobody is late (roster.json at_t)."""
    for cfg in ("ru", "en"):
        ours = {str(ids.uuid("shift", k, cfg)) for k in ("20:W+0.wed", "28:W+0.fri")}
        assert clockins.kept_empty(cfg, clock.anchors(cfg, dt.datetime(2026, 11, 13, 10, 30))) == ours
        assert str(ids.uuid("shift", "28:W+0.thu", cfg)) not in clockins.kept_empty(cfg, clock.anchors(cfg, dt.datetime(2026, 11, 13, 6, 0)))
