"""The knowledge base's unanswered questions (`assistant/<cfg>/gaps.json`) as `seeder.core.gaps.plan` places them, without
a database. Needs the product on the path (run it in the install's Python)."""
import datetime as dt
import json
from collections import Counter

import pytest

from seeder import clock, inputs
from seeder.core import gaps

DAYS = [dt.datetime(2026, 11, 2, 10, 30) + dt.timedelta(n) for n in range(40)] + [dt.datetime(2026, 12, 2, 20, 0)]


def placed(at):
    a = clock.anchors("ru", at)
    return a, *gaps.plan("ru", a)


@pytest.mark.parametrize("at", DAYS, ids=lambda d: f"{d:%m-%d}")
def test_every_ask_and_act_is_before_T_and_in_the_order_the_commands_need(at):
    try:
        a, events, skipped = placed(at)
    except ValueError:
        pytest.skip("no build of the seed at this day")
    assert skipped == []
    held = {g["key"]: g for g in gaps.files("ru")}
    first, closed = {}, set()
    for e in events:
        assert e["at"].replace(tzinfo=None) <= a["T"] + dt.timedelta(hours=1)  # Kazan's clock is an hour behind
        assert e["at"] >= gaps.workday.Clock("ru", a).t - dt.timedelta(29)
        if e["do"] == "ask":
            first.setdefault(e["gap"], e["at"])
            continue
        assert e["gap"] in first and e["gap"] not in closed
        if e["do"] == "join":
            assert e["into"] in first and e["into"] not in closed
        if e["do"] == "give":
            assert e["due"] > a["T"].date()
        else:
            closed.add(e["gap"])
        # whoever acts has every ask the act counts behind them
        asked = [x["at"] for x in events if x["gap"] == e["gap"] and x["do"] == "ask"]
        assert all(x < e["at"] for x in asked) or e["do"] == "dismiss"
    assert set(first) == set(held)


def test_the_questions_are_the_mix_the_screen_shows():
    """9 with nobody on them, 2 given, 3 closed; the top one is customers' and ahead of the next by three asks."""
    _, events, _ = placed(dt.datetime(2026, 12, 2, 20, 0))
    acts = Counter(e["do"] for e in events if e["do"] != "ask")
    assert acts == {"give": 2, "found": 1, "dismiss": 1, "join": 1}
    into = {e["gap"]: e["into"] for e in events if e["do"] == "join"}
    asks = Counter(into.get(e["gap"], e["gap"]) for e in events if e["do"] == "ask")
    (top, most), (_, second) = asks.most_common(2)
    assert (top, most) == ("loan-car", 10) and most - second >= 3
    demo = inputs.load("assistant/ru/gaps.json")["live_demo"]
    assert not next(g for g in gaps.files("ru") if g["key"] == demo)["then"]


def test_the_product_takes_every_question():
    from traciora.core.commands.knowledge_gaps import reject

    assert {g["key"]: reject(g["topic"], g["question"]) for g in gaps.files("ru")} == {g["key"]: None for g in gaps.files("ru")}
    assert len({g["topic"].lower() for g in gaps.files("ru")}) == len(gaps.files("ru"))


def test_a_question_closed_by_a_page_names_one_its_askers_read():
    pages = json.loads((inputs.SEED / "kb/_build/registry-ru.json").read_text(encoding="utf-8"))
    for g in gaps.files("ru"):
        for x in g["then"]:
            if x["do"] == "found":
                assert (inputs.SEED / "kb/ru" / x["path"]).is_file() and gaps.page("ru", x["path"])
                assert pages[x["path"]]["visibility"] == "public" or all(by != gaps.CUSTOMER for _, by in g["asks"])


def test_who_gives_and_closes_may_publish_and_who_is_given_may_propose():
    """The product's rungs (TRACIORA_KNOWLEDGE_PUBLISH_FROM senior, _PROPOSE_FROM middle), by the seed's ladder."""
    rank = {s["slot"]: s["rank"] for s in inputs.load("tenant/ladder.json")["slots"]}
    for g in gaps.files("ru"):
        for x in g["then"]:
            assert rank[x["by"]] in ("senior", "admin") and rank[x.get("to", x["by"])] in ("middle", "senior", "admin")


def test_a_configuration_without_the_file_has_no_questions():
    assert gaps.files("en") == [] and gaps.plan("en", clock.anchors("en", dt.datetime(2026, 11, 13, 10, 30))) == ([], [])
