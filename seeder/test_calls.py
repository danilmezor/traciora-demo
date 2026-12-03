"""The Russian story calls read through the calls step's mapping, on the nominal dates their files were written for, and
grouped by the product's own call-log rule; then the background calls of a T: nothing is written. Runs in the product's
environment."""
import datetime as dt
import itertools
from zoneinfo import ZoneInfo

import pytest

from traciora.core.phonecalls.config import load_phonecalls_config
from traciora.core.phonecalls.ingestion import call_log

from seeder import clock, inputs
from seeder.core import call_bank, calls_background
from seeder.core import calls as step


def test_the_russian_calls_map_to_the_counts_the_design_states():
    files = inputs.STORY_FILES[("calls", "ru")]
    built = {"calls": {str(n): {"day": d["call"]["nominal_date"]} for n, d in files.items()}, "stories": {}}
    found = step.calls("ru", built)
    legs = {n: x for n, _, _, x in found}
    shops = step.places("ru")
    group = {key: next(x["ext"] for x in p["extensions"] if x.get("slot") is None) for key, p in shops.items()}
    desks = {key: {x["ext"] for x in p["extensions"]} for key, p in shops.items()}

    assert len(found) == 36
    assert sum(len(x) for x in legs.values()) == 49
    misses = {n: x for n, x in legs.items() if all(leg.status == "no_answer" for leg in x)}
    morning = legs[16][1:]
    assert sorted(misses) == [18, 19, 20]
    for x in [*misses.values(), morning]:
        assert [leg.ring_s for leg in x] == [20, 15, 15, 15] and {leg.rang for leg in x[1:]} == {"301", "302", "303"}
        assert {leg.started_at - x[0].started_at for leg in x[1:]} == {dt.timedelta(seconds=20)}
    assert morning[0].rang == "302" and morning[0].started_at.strftime("%H:%M") == "10:05"
    assert morning[0].started_at.date() == legs[16][0].started_at.date() and morning[0].caller == legs[16][0].caller
    for n, d, _, x in found:
        assert {leg.rang for leg in x} <= desks[d["call"]["site"]]
        assert all((leg.caller if leg.kind == "outbound" else leg.dialled) == group[d["call"]["site"]] for leg in x)
    assert len({leg.dialled if leg.kind == "outbound" else leg.caller for x in legs.values() for leg in x}) == 28
    assert all(len(leg.caller if leg.kind != "outbound" else leg.dialled) == 11 for x in legs.values() for leg in x)

    grouped, waiting = call_log.group([leg for x in legs.values() for leg in x], now=dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc),
                                      internal_digits=step.Log.internal_digits, menu_line=None)
    assert (len(grouped), waiting) == (37, [])
    assert sum(c.missed for c in grouped) == 4 and sum(c.direction == "outbound" for c in grouped) == 2

    spoken = [d for _, d, _, _ in found if d.get("transcript")]
    assert len(spoken) == 33
    for d in spoken:
        text, segments = step.dialogue(d, {"manager": "manager", "customer": "customer"})
        assert len(text.splitlines()) == len(segments) and [s["sequence"] for s in segments] == list(range(len(segments)))
        assert {s["speaker_label"] for s in segments} <= {"manager", "customer"}
    verdicts = [d["verdict"] for d in spoken]
    assert sum(v["score"] is not None for v in verdicts) == 26
    assert sorted(d["number"] for d in spoken if not d["verdict"]["result_public"]["judged"]) == [8, 11]


NOMINAL, AFTER_CLOSING = dt.datetime(2026, 11, 13, 10, 30), dt.datetime(2026, 12, 3, 8, 30)
HOME = ZoneInfo("Europe/Ulyanovsk")


def background(asked, busy=()):
    a = clock.anchors("ru", asked)
    T = a["T"].replace(tzinfo=HOME)
    return a, T, calls_background.plan(a, T, step.places("ru"), {"79072144217"}, busy)


def words(calls):
    return [(c.key, c.start, c.number, c.desk, c.ring, c.talk, c.script and c.script.turns) for c in calls]


@pytest.mark.parametrize("asked", [NOMINAL, AFTER_CLOSING, dt.datetime(2026, 11, 22, 9, 5), dt.datetime(2026, 11, 16, 14, 0), dt.datetime(2027, 1, 3, 12, 0)])
def test_the_background_calls_keep_t_the_roster_and_the_call_back_list(asked):
    a, T, planned = background(asked)
    assert words(planned) == words(background(asked)[2])
    shops = step.places("ru")
    legs = [leg for c in planned for leg in step.background_legs(c, "ru", shops[c.site])]
    assert max(leg.started_at + dt.timedelta(seconds=leg.ring_s + leg.talk_s) for leg in legs) <= T - dt.timedelta(minutes=2)
    assert len({leg.source_key for leg in legs}) == len(legs) and all(len(c.number) == 11 for c in planned)
    assert "79072144217" not in {c.number for c in planned}
    for c in planned:
        local = c.start.astimezone(ZoneInfo(shops[c.site]["tz"]))
        assert not clock.closed("ru", local.date())
        if c.slot:
            assert a["works"](int(c.slot), local.date()) and dt.time(9) <= local.time() < dt.time(20)
    by_desk = {}
    for c in planned:
        if c.talk:
            by_desk.setdefault(c.slot, []).append((c.start, c.end))
    assert all(x[1] < y[0] for took in by_desk.values() for x, y in itertools.pairwise(sorted(took)))

    # the list as the product makes it: its own grouping and its own rule for a miss that was followed up
    grouped, waiting = call_log.group(legs, now=T, internal_digits=step.Log.internal_digits, menu_line=None)
    assert len(grouped) == len(planned) and waiting == []
    talked = {}
    for c in planned:
        if c.talk:
            talked.setdefault(c.number, []).append(c.start)
    left = [c for c in planned if c.direction == "inbound" and not c.slot and not any(t > c.start for t in talked.get(c.number, []))]
    listed_from = dt.datetime.combine(T.date() - dt.timedelta(7), dt.time(), HOME)
    for site, want in inputs.value("calls.queue_at_t", "ru").items():
        if site in shops:
            mine = [c for c in left if c.site == site and c.start >= listed_from]
            assert (len(mine), sum(c.start.astimezone(HOME).date() == T.date() for c in mine)) == (want["waiting"], want["from_today"]), site
    since = [c for c in left if c.site == "main" and a["s3_fix"] <= c.start.astimezone(HOME).date() and c.start < listed_from]
    assert len(since) == inputs.value("calls.callback.main.after", "ru")["never_named"]


def test_the_background_calls_are_whole_and_score_as_the_advisors_sheets_intend():
    _, _, planned = background(NOMINAL)
    card = load_phonecalls_config().scorecard
    scores, judged = {}, 0
    for c in planned:
        if not c.script:
            continue
        assert call_bank.faults(c.script) == [] and {role for role, _ in c.script.turns} <= {"manager", "customer"}
        public, sealed, score = step.background_verdict(c, card, "100", HOME)
        assert public["judged"] == (c.direction == "inbound")
        if not public["judged"]:
            continue
        judged += 1
        assert public["unverified"] == [] and public["call_type"] == c.script.type and public["outcome"] == c.script.outcome
        said = dict(enumerate(text for _, text in c.script.turns))
        assert all(sealed["checks"][x["key"]] in said[x["segment"]] for x in public["checks"])
        car, job = c.script.ctx["car_model"][""], c.script.job
        assert not car.startswith(call_bank.NOT_ON.get(job, ("-",))) and (job != "atf_service" or not car.startswith(call_bank.NO_AUTOMATIC_SAID)), (car, job)
        if c.script.type == "new_enquiry":
            scores.setdefault(c.slot, []).append(score)
    assert judged > 2000
    mean = {slot: sum(x) / len(x) for slot, x in scores.items()}
    want = {"5": 78, "6": 72, "7": 47, "29": 66, "16": 86, "17": 61, "22": 48, "23": 39, "24": 74}  # calls/DESIGN.md, the sheets' expected scores
    assert all(abs(mean[slot] - x) < 5 for slot, x in want.items()), mean
