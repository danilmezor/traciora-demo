"""The Russian demo's day reports: ledger `calls.day_reports`, the last fourteen days that have a judged call. The product's own
code reads each person's day, chooses the highlights and the checks to work on, keeps only what its rules allow, renders and
publishes (`day_report`, `day_report_store`); where its model would write, the words come from the stored verdicts' quotes, the
scorecard's names and anchors and the bank's own level-2 wordings. No model is called and the stored `model` is null.

Days are written oldest first, each at 21:30 home time or at T when that is earlier, so a report reads the one before it. T's own
day has one only when T is the close. The days of the story calls before the fourteen are left out."""
import dataclasses
import datetime as dt
import re

DAYS = 14
WRITTEN_AT = dt.time(21, 30)
# New words of the seed, beside the product's own (its scorecard, its `phonecalls.day_report` and `calls.tags`).
MOVED = "«{check}»: {now}, неделей раньше {before}"
OF = "{done} из {chances}"
CLOSE = "На следующую смену одна задача: «{check}»."
CLOSE_CLEAN = "Сегодня по карточке нечего добавить."
# The scorecard's anchors say «Назвал», «Предложил»: a woman's report and the strength of her call have them in the feminine.
PAST = re.compile(r"(?<![а-яё])(назвал|уточнил|выяснил|подтвердил|предложил|записал|согласовал|повторил|ответил|спросил|объяснил|сделал|закончил"
                  r"|перешёл)(?![а-яё])", re.I)
HIMSELF = {"представился": "представилась", "перешёл": "перешла"}


def anchor(check, level, woman):
    """What the scorecard says of a check at a level, as a sentence in the person's gender."""
    text = check.anchors[level].rstrip(".")
    if woman:
        text = PAST.sub(lambda m: HIMSELF.get(m[0].lower(), m[0] + "а"), text)
        for he, she in HIMSELF.items():
            text = re.sub(rf"(?<![а-яё]){he}(?![а-яё])", she, text)
    return text + "."


def told(pick, person, checks, woman, tags):
    """One highlight in the scorecard's and the product's words."""
    call = next(c for c in person.calls if c.interaction_id == pick["interaction_id"])
    kind, strongest = pick["kind"], max(call.public["checks"], key=lambda c: (c["level"], checks[c["key"]].weight), default=None)
    if kind == "best_call" and strongest and strongest["level"] == 2:
        return f"{pick['at']}. {anchor(checks[strongest['key']], 2, woman)}"
    if kind == "saved_call":
        return f"{pick['at']}. {anchor(checks['objection'], 2, woman)}"
    if kind == "got_away" and pick["check"] and call.level(pick["check"]) < 2:
        return f"{pick['at']}. {anchor(checks[pick['check']], call.level(pick['check']), woman)}"
    if kind == "moved_check":
        rate = lambda r: OF.format(done=r.done, chances=r.chances)  # noqa: E731
        key = pick["check"]
        return MOVED.format(check=checks[key].name, now=rate(person.rates_now[key]), before=rate(person.rates_before[key])) + "."
    if kind == "callback":
        return f"{pick['at']}, {tags['callback_' + pick['state']]}."
    if kind == "rang_twice":
        return f"{pick['at']}, {tags['repeat_caller']}."
    return None


def compose(person, picks, core, card, woman, say, tags):
    """The answer the product's coach would give on `person`'s day, out of stored words; `say` gives a call's better wording of a check."""
    checks = {c.key: c for c in card.checks}
    went, used = [], set()
    for call in sorted(person.calls, key=lambda c: -(c.score or 0)):
        own = [c for c in call.public["checks"] if c["level"] == 2 and c["key"] not in used and c["key"] != "greeting"
               and len((call.sealed.get("checks") or {}).get(c["key"], "").split()) >= 3]
        if own and len(went) < 3:
            best = max(own, key=lambda c: checks[c["key"]].weight)
            used.add(best["key"])
            went.append({"check": best["key"], "interaction_id": call.interaction_id, "quote": call.sealed["checks"][best["key"]]})
    rows = []
    for key in core:
        for call in sorted((c for c in person.calls if c.level(key) in (0, 1)), key=lambda c: c.level(key)):
            if better := say(call, key):
                rows.append({"check": key, "interaction_id": call.interaction_id, "instead_of": call.sealed["checks"][key], "say": better})
                break
    tried, yesterday = (person.yesterday or {}).get("try_tomorrow"), None
    if tried:
        done = next((c for c in person.calls if c.level(tried) == 2), None)
        yesterday = {"check": tried, "done": done is not None, "quote": done.sealed["checks"][tried] if done else None}
    highlights = [{"kind": p["kind"], "interaction_id": p["interaction_id"], "text": text} for p in picks if (text := told(p, person, checks, woman, tags))]
    return {"went_well": went, "highlights": highlights, "core": rows, "yesterday": yesterday,
            "close": CLOSE.format(check=checks[core[0]].name) if core else CLOSE_CLEAN}


def write(conn, connection, card, T, closes, women, scripts):
    """The reports of the last `DAYS` days up to T under `connection`; the rows written. `closes` is the home shops' closing time,
    `women` the person ids of the advisors who are, `scripts` a background call's script by its interaction id."""
    from traciora.core.common import i18n
    from traciora.core.phonecalls import day_report
    from traciora.core.phonecalls.ingestion import day_report_store

    def say(call, key):
        tried = call.sealed.get("try_next") or {}
        if tried.get("check") == key:
            return tried["say"]
        script = scripts.get(call.interaction_id)
        return script.better(key) if script else None

    zone, rows = T.tzinfo.key, 0
    last = T.date() if T.time() >= closes else T.date() - dt.timedelta(1)
    with i18n.locale_scope("ru"):
        labels = {**i18n.section("phonecalls.day_report"), **{f"check.{c.key}": c.name for c in card.checks}}
        tags = i18n.section("calls.tags")
    for back in range(DAYS - 1, -1, -1):
        day = last - dt.timedelta(back)
        at = min(dt.datetime.combine(day, WRITTEN_AT, T.tzinfo), T)
        with conn.transaction():
            people, _ = day_report_store.person_days(conn, day=day, scorecard=card, zone=zone, now=at)
            for person in people:
                person = dataclasses.replace(person, read_at=at)
                picks, core = day_report.candidates(person, person.facts["callback_states"]), day_report.core_checks(person, card)
                answer = day_report.kept(compose(person, picks, core, card, person.person_id in women, say, tags), person, picks, core)
                day_report_store.publish(conn, connection, day_report.Written(
                    person=person, text=day_report.render_text(answer, labels), model=None, scorecard_version=card.version,
                    highlights=day_report.kept_highlights(answer, picks, core, card)))
                rows += 1
    return rows
