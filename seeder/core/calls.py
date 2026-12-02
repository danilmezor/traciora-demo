"""The step `calls`: the story calls of `v1/calls/<cfg>/` in the core database the way the product's phone pipeline puts
them there. Their legs are a seed call log the product reads (`call_log_store.read`), one read per call day at the end
of that day and a last one at T, so the product groups the legs into calls, writes each call, lands the misses and
follows them up. Each answered call is then attributed to its file's advisor as the extension's one person, and gets a
recording row with no audio, its transcript and its verdict through `commands/interactions.py` (calls/DESIGN.md section 1).

A file's `call` maps to legs, each dialling its shop's group line (the places file's extension with no slot): an
answered call is one leg on the desk that answered with the file's ring and talk; a miss is its file's legs, the first
desk at the start and the others together when the first one's ring ends; an outbound call is one leg placed from its
desk to the callee. Numbers are dialled digits in international form. The recording, transcript and analysis ids are
`ids.uuid` of the call's number; the call's id is the product's own.

The Russian configuration also has the background calls of the five weeks up to T (`calls_background.plan`, assembled from
`v1/calls/bank-ru`). They go the same way under a connection of their own (`BACKGROUND`), so the story calls and the
statements that count them stay as they are; their verdicts are the product's own `judge.verdict` of an answer composed
here, so a level stands only where its quote is found on its line. Then the day reports (`call_reports`)."""
import datetime as dt
import hashlib
import json
import re
from zoneinfo import ZoneInfo

import psycopg

from seeder import clock, ids, inputs, manifest
from seeder.core import call_reports, calls_background

CONNECTOR, LABEL, BACKGROUND = "seed", "pbx", "desk"
PROVIDER = f"{CONNECTOR}:{LABEL}"
PROVIDERS = [PROVIDER, f"{CONNECTOR}:{BACKGROUND}"]
COUNTRY = {"en": "1", "ru": "7"}  # the calling code before a number a file writes without one
# Call 16's caller rang that morning and nobody answered (its call_log note: the hour, the first desk, then every desk).
# Call 31's earlier misses stay out: its file names no desk they rang after the first.
MORNING_MISS = 16


def digits(number, cfg):
    """A phone as the call log carries it: its digits, after the configuration's calling code when it has none."""
    found = re.sub(r"\D", "", number)
    return found if number.strip().startswith("+") else COUNTRY[cfg] + found


def places(cfg):
    """Each shop of the places file by its key."""
    return {p["key"]: p for p in inputs.load(f"tenant/roles-and-places.{cfg}.json")["places"]}


# Why a check does not apply to a background call. The first five are the story calls' own words, the sixth is new.
NOT_DUE = {"known": "Клиент уже известен: менеджер называет его по имени.", "no_price_asked": "Клиент не спрашивал о цене.",
           "named_time": "Клиент сам назвал день и час раньше, чем менеджер успел что-то предложить.", "no_doubt": "Клиент не высказал сомнений.",
           "will_call": "Договорённости нет: клиент сказал, что позвонит сам.", "no_visit_needed": "Визит не нужен: клиент звонил только узнать.",
           "no_agreement": "На звонке ни о чём не договорились: ни о визите, ни об обратном звонке."}


def rings(at, caller, line, desks, key):
    """The legs of a miss at the shop line `line`: the first desk (extension, seconds, status) alone, then the others together
    when its ring ends."""
    from traciora.core.phonecalls.ingestion.contracts import CallLeg

    first = desks[0][1]
    return [CallLeg(started_at=at + dt.timedelta(seconds=first if i else 0), caller=caller, dialled=line, rang=desk,
                    answered_by=None, context="", ring_s=ring, talk_s=0, status=status, kind="staff", recording_id=None,
                    source_key=f"{key}{i + 1}") for i, (desk, ring, status) in enumerate(desks)]


def legs(d, start, cfg, place):
    """The call-log legs of the call file `d` that starts at `start` (aware) at the shop `place`: CallLeg rows of the
    product's contract, the call's own first; for call 16 then the four legs of its morning miss."""
    from traciora.core.phonecalls.ingestion.contracts import CallLeg

    c, key = d["call"], f"{cfg}/{d['number']}"
    line = next(x["ext"] for x in place["extensions"] if x.get("slot") is None)
    if c["direction"] == "outbound":
        callee = digits(c["callee_phone"], cfg)
        return [CallLeg(started_at=start, caller=line, dialled=callee, rang=c["placed_from"], answered_by=callee,
                        context="", ring_s=c["ring_s"], talk_s=c["talk_s"], status="answered", kind="outbound",
                        recording_id=None, source_key=f"{key}/1")]
    caller = digits(c["caller_phone"], cfg)
    if c.get("legs"):
        return rings(start, caller, line, [(x["extension"], x["ring_s"], x["status"]) for x in c["legs"]], f"{key}/")
    own = [CallLeg(started_at=start, caller=caller, dialled=line, rang=c["answered_by"], answered_by=c["answered_by"],
                   context="", ring_s=c["ring_s"], talk_s=c["talk_s"], status="answered", kind="staff", recording_id=None,
                   source_key=f"{key}/1")]
    if d["number"] != MORNING_MISS:
        return own
    note = d["call_log"].get("earlier_miss") or d["call_log"]["missed_before"]
    at = dt.datetime.combine(start.date(), dt.time.fromisoformat(re.search(r"\d\d:\d\d", note)[0]), start.tzinfo)
    every = sorted(x["ext"] for x in place["extensions"] if x.get("slot") and not x["slot"].startswith("F"))
    return own + rings(at, caller, line, [(re.search(r"first desk (\d+)", note)[1], 20, "no_answer")] + [(x, 15, "no_answer") for x in every], f"{key}/miss/")


def background_legs(call, cfg, place):
    """The call-log legs of a background call (`calls_background.Call`), in the shapes `legs` gives the story calls."""
    from traciora.core.phonecalls.ingestion.contracts import CallLeg

    line, key = next(x for x in place["extensions"] if x.get("rings")), f"{cfg}/{call.key}/"
    if call.direction == "inbound" and call.desk is None:
        return rings(call.start, call.number, line["ext"], [(call.first, 20, "no_answer")] + [(x, 15, "no_answer") for x in sorted(line["rings"])], key)
    out = call.direction == "outbound"
    return [CallLeg(started_at=call.start, caller=line["ext"] if out else call.number, dialled=call.number if out else line["ext"], rang=call.desk,
                    answered_by=(call.number if out else call.desk) if call.talk else None, context="", ring_s=call.ring, talk_s=call.talk,
                    status="answered" if call.talk else "no_answer", kind="outbound" if out else "staff", recording_id=None, source_key=key + "1")]


def taken(shop_dsn, found):
    """Every phone a background caller must not have: the story calls' numbers and the shop database's own."""
    with psycopg.connect(shop_dsn) as conn:
        held = {digits(r[0], "ru") for r in conn.execute("SELECT phone FROM shop.customer WHERE phone IS NOT NULL")}
    return held | {x for *_, each in found for leg in each for x in (leg.caller, leg.dialled)}


def answer(script, card):
    """What a judge would answer on an assembled call: each check at the level its words were said for, quoting them. A level 0
    with no words is quoted on the customer's unanswered doubt or on the manager's last line; a customer who said what they
    need without being asked is level 1 of `need_discovery`."""
    staff = [i for i, (role, _) in enumerate(script.turns) if role == "manager"]
    due = [c for c in card.checks if c.key not in script.na and (c.applies == "inbound" or script.type == "new_enquiry")]
    checks = []
    for check in due:
        proof = script.proof.get(check.key)
        if proof is None:
            at, level = staff[-1], 0
            if check.key == "need_discovery" and script.levels.get(check.key):
                at, level = staff[min(1, len(staff) - 1)], 1
            elif check.key == "objection" and script.state.get("doubt_line") is not None:
                said = script.lines[script.state["doubt_line"]][1]
                at = next(i for i, (role, t) in enumerate(script.turns) if role == "customer" and said in t)
            proof = {"segment": at, "quote": script.turns[at][1], "level": level}
        turn = script.turns[proof["segment"]][1]
        quote = proof["quote"] if len(re.findall(r"\w+", proof["quote"])) >= 3 else turn
        checks.append({"key": check.key, "level": proof["level"], "segment": proof["segment"], "quote": quote})
    weight = {c.key: c.weight for c in card.checks}
    named = {c.key: c for c in card.checks}
    lost = sorted((c for c in checks if c["level"] < 2), key=lambda c: -weight[c["key"]] * (2 - c["level"]))
    won = [c for c in checks if c["level"] == 2 and script.turns[c["segment"]][0] == "manager"]
    strength = max(won, key=lambda c: weight[c["key"]], default=None)
    say = next(((c, said) for c in lost for said in [script.better(c["key"])] if said), None)
    return {"call_type": script.type, "checks": checks, "na": [{"key": k, "why": NOT_DUE[why]} for k, why in script.na.items()],
            "outcome": script.outcome, "no_visit_reason": script.no_visit_reason, "tags": script.tags, "asr_quality": "ok",
            "strength": strength and {"segment": strength["segment"], "quote": strength["quote"],
                                      "why": call_reports.anchor(named[strength["key"]], 2, script.ctx["_a"] == "f")},
            "try_next": say and {"check": say[0]["key"], "instead_of": say[0]["quote"], "say": say[1]}}


def background_verdict(call, card, line, zone):
    """(public, sealed, score) of a background call's verdict; an outbound call is not judged."""
    from traciora.core.phonecalls import judge

    if call.direction == "outbound":
        return {"scheme": "scorecard", "judged": False, "direction": "outbound", "checks": [], "tags": []}, None, None
    facts = judge.CallFacts(direction="inbound", started_local=f"{call.start.astimezone(zone):%Y-%m-%d %H:%M}", line=line, answered_by=call.desk,
                            ring_s=call.ring, talk_s=call.talk, repeat_caller=call.repeat)
    found = judge.verdict(answer(call.script, card), [judge.Line(i, role, text) for i, (role, text) in enumerate(call.script.turns)], card, facts)
    return found.public(card, line=line), found.sealed(), found.score


def dialogue(d, labels):
    """The stored dialogue of the call file `d`: one line a segment, its speaker's label (the product's role labels) and
    its words, as the restoration writes it; with the segments as the transcript keeps them."""
    segments = d["transcript"]["segments"]
    return "\n".join(f"{labels[s['speaker_label']]}: {s['text']}" for s in segments), segments


def calls(cfg, built):
    """Every call file of the configuration with its start: the manifest's day of the call at the file's local start, on
    its shop's clock, and its legs. A story whose manifest phone is not the file's number is refused, every case listed."""
    shops = places(cfg)
    found, wrong = [], []
    for n, d in sorted(inputs.STORY_FILES[("calls", cfg)].items()):
        c = d["call"]
        day = dt.date.fromisoformat(str(built["calls"][str(n)]["day"]))
        start = dt.datetime.combine(day, dt.time.fromisoformat(c["local_start"]), ZoneInfo(shops[c["site"]]["tz"]))
        story = built["stories"].get(f"call.{n:02d}") or built["stories"].get(d["story"])
        number = c.get("caller_phone") or c.get("callee_phone")
        if story and story["phone"] and digits(story["phone"], cfg) != digits(number, cfg):
            wrong.append(f"call {n}: {number} in the file, story {d['story']} has {story['phone']} in the shop database")
        found.append((n, d, start, legs(d, start, cfg, shops[c["site"]])))
    if wrong:
        raise SystemExit("the call files and the shop database disagree:\n  " + "\n  ".join(wrong))
    return found


class Log:
    """The seed's call log as a `CallLogSource`: every leg it holds that started in [since, now)."""

    internal_digits = 3

    def __init__(self, held):
        self.held = sorted(held, key=lambda leg: (leg.started_at, leg.source_key))

    def call_legs(self, since, *, now):
        from traciora.core.phonecalls.ingestion.contracts import CallLogRead

        return CallLogRead(legs=tuple(x for x in self.held if since <= x.started_at < now), covered_from=since, unplaced=(), refused=0)

    def recording_names(self, recording_id):
        return (recording_id,)


def read_log(conn, label, held, ends):
    """The connection `label`'s call log read by the product at each instant of `ends`: (connection, rows written)."""
    from traciora.core.phonecalls.ingestion import call_log_store, repository
    from traciora.core.security import tenant_binding

    connection, log, rows = repository.connection_for(conn, CONNECTOR, label), Log(held), 0
    for now in ends:
        with tenant_binding.at(now):
            outcome = call_log_store.read(conn, connection, log, now=now, run_kind="backfill")
        if outcome is None or outcome.error:
            raise SystemExit(f"the call log read at {now:%Y-%m-%d %H:%M} failed: {outcome and outcome.error}")
        rows += 1 + outcome.legs + outcome.calls + outcome.missed
    # The product stamps a read with the wall clock, which is after T on a build before opening: each read is dated when it read.
    conn.execute("UPDATE interactions.recording_run SET started_at = (checkpoint->>'read_at')::timestamptz,"
                 " finished_at = (checkpoint->>'read_at')::timestamptz WHERE provider = %s", (connection.provider,))
    return connection, rows


def attribute(conn, connection, provider, cfg, first, slot):
    """The call of the leg `first` given to the person who sat at the desk (tier 5): not the roster's presumption, and not the
    desk's owner today, since desk 103 changed hands. Its id and its answered and ended instants."""
    from traciora.core.commands.interactions import add_participant, record_contact

    interaction, started, answered, ended = conn.execute(
        "SELECT i.id, i.started_at, i.answered_at, i.ended_at FROM interactions.call_leg l JOIN interactions.interaction i ON i.id = l.interaction_id"
        " WHERE l.provider = %s AND l.started_at = %s AND l.extension = %s AND l.talk_s > 0", (provider, first.started_at, first.rang)).fetchone()
    interaction, person = str(interaction), str(ids.uuid("person", str(slot), cfg))
    record_contact(conn, connection.actor_id, interaction, person_id=person, person_confidence_tier=5,
                   attributed_by="pbx_extension", started_at=started)
    # The roster's handler row goes with its presumption, by the statement call_log_store._write_call uses.
    conn.execute("DELETE FROM interactions.interaction_participant WHERE interaction_id = %s AND role = 'handler'"
                 " AND created_by = %s", (interaction, connection.actor_id))
    add_participant(conn, connection.actor_id, interaction_id=interaction, person_id=person, role="handler", from_at=answered)
    return interaction, ended


def store(conn, connection, cfg, key, interaction, ended, t, text, segments, verdict):
    """The call's recording row (no audio), its transcript `t` with the lines, and its verdict; the rows written."""
    from traciora.core.commands.interactions import append_segments, attach_media, record_analysis, upsert_transcript

    media, transcript = str(ids.uuid("call-recording", key, cfg)), str(ids.uuid("call-transcript", key, cfg))
    attach_media(conn, connection.actor_id, media, kind="recording", subject_type="interaction", subject_id=interaction,
                 interaction_id=interaction, mime="audio/wav", duration_s=t["duration_s"], pii_state="unscanned", source="pbx",
                 sha256=hashlib.sha256(ids.name("call-recording", key, cfg).encode()).digest())
    upsert_transcript(conn, connection.actor_id, transcript, interaction_id=interaction, media_id=media, engine=t["engine"],
                      engine_version=t["engine_version"], language=t["language"], text=text, pii_state=t["pii_state"],
                      word_count=t["word_count"], duration_s=t["duration_s"], is_current=True)
    append_segments(conn, connection.actor_id, transcript, [
        {k: s[k] for k in ("start_ms", "end_ms", "speaker_label", "text", "confidence")} for s in segments])
    record_analysis(conn, connection.actor_id, interaction_id=interaction, transcript_id=transcript, produced_at=ended, is_current=True, **verdict)
    return 5 + len(segments)


def step(cfg, client_id, replace):
    from traciora.core.core_db.engine import connect, tenant_dsn
    from traciora.core.phonecalls.config import load_phonecalls_config
    from traciora.core.phonecalls.ingestion import processing, repository

    built = manifest.read(manifest.shop_dsn(client_id))
    if built.get("cfg") != cfg:
        raise SystemExit(f"the shop database is built for {built.get('cfg')}, not {cfg}")
    found = calls(cfg, built)
    if replace:
        reset(cfg, client_id)
    home, shops = ZoneInfo(built["zone"]), places(cfg)
    T = dt.datetime.strptime(built["T"], manifest.FORMAT).replace(tzinfo=home)

    def day_ends(starts):
        return sorted({min(dt.datetime.combine(x.astimezone(home).date() + dt.timedelta(days=1), dt.time(), home), T) for x in starts} | {T})

    config = load_phonecalls_config()
    card, labels = config.scorecard, config.role_labels
    restoration, verdicts = processing.restoration_fingerprint(config, client_id=client_id), processing.verdict_version(config)

    def engine(version):
        return version.split(repository.RESTORE_MARK)[0] + repository.RESTORE_MARK + restoration

    with connect(tenant_dsn(client_id)) as conn:
        conn.autocommit = True
        if conn.execute("SELECT exists (SELECT 1 FROM interactions.recording_run WHERE provider = ANY(%s))", (PROVIDERS,)).fetchone()[0]:
            raise SystemExit("the calls are loaded already: run the step with --replace")
        connection, rows = read_log(conn, LABEL, [leg for *_, x in found for leg in x], day_ends(start for _, _, start, _ in found))
        with conn.transaction():
            for n, d, _, held in found:
                if not d.get("transcript"):
                    continue
                first, t, v = held[0], d["transcript"], d["verdict"]
                interaction, ended = attribute(conn, connection, PROVIDER, cfg, first, d["cast"]["advisor"]["slot"])
                text, segments = dialogue(d, labels)
                public = v["result_public"] | {"scorecard": card.version, "weights": card.weights_version, "line": first.dialled
                                               if first.kind != "outbound" else first.caller}
                rows += store(conn, connection, cfg, n, interaction, ended, t | {"engine_version": engine(t["engine_version"])}, text, segments,
                              dict(kind=v["kind"], prompt_version=verdicts, result_public=public, score=v["score"],
                                   result_enc=json.dumps(v["result_enc_plain"], ensure_ascii=False) if v["result_enc_plain"] else None))
        if cfg == "ru":
            rows += background(conn, cfg, clock.anchors(cfg, manifest.at()), T, shops, taken(manifest.shop_dsn(client_id), found), found, day_ends, card,
                               labels, engine, verdicts)
    return rows


def background(conn, cfg, a, T, shops, numbers, found, day_ends, card, labels, engine, verdicts):
    """The background calls of `calls_background.plan`, under their own connection; the rows written."""
    busy = [(d["cast"]["advisor"]["slot"], start, start + dt.timedelta(seconds=sum(x.ring_s + x.talk_s for x in held[:1])))
            for _, d, start, held in found if d["cast"].get("advisor") and d.get("transcript")]
    planned = calls_background.plan(a, T, shops, numbers, [(str(slot), start, end) for slot, start, end in busy])
    held = {call.key: background_legs(call, cfg, shops[call.site]) for call in planned}
    connection, rows = read_log(conn, BACKGROUND, [leg for x in held.values() for leg in x], day_ends(call.start for call in planned))
    scripts = {}
    heard = next(d["transcript"] for _, d, _, _ in found if d.get("transcript"))  # the story transcripts' engine, language and state
    with conn.transaction():
        for call in planned:
            if not call.talk:
                continue
            first = held[call.key][0]
            interaction, ended = attribute(conn, connection, PROVIDERS[1], cfg, first, call.slot)
            rows += 1
            if not call.script:
                continue
            scripts[interaction] = call.script
            turns, line = call.script.turns, first.caller if call.direction == "outbound" else first.dialled
            public, sealed, score = background_verdict(call, card, line, ZoneInfo(shops[call.site]["tz"]))
            t = {"engine": heard["engine"], "engine_version": engine(heard["engine_version"]), "language": heard["language"], "pii_state": heard["pii_state"],
                 "word_count": sum(len(text.split()) for _, text in turns), "duration_s": float(call.talk)}
            rows += store(conn, connection, cfg, call.key, interaction, ended, t, "\n".join(f"{labels[role]}: {text}" for role, text in turns),
                          [{"start_ms": None, "end_ms": None, "speaker_label": role, "text": text, "confidence": None} for role, text in turns],
                          dict(kind="scorecard", prompt_version=verdicts, score=score, result_enc=json.dumps(sealed, ensure_ascii=False) if sealed else None,
                               result_public=public | {"scorecard": card.version, "weights": card.weights_version, "line": line, "media_version": 1}))
    women = {str(ids.uuid("person", slot, cfg)) for slot in calls_background.RING if inputs.load(f"calls/bank-ru/advisors/{slot}.json")["gender"] == "f"}
    return rows + call_reports.write(conn, connection, card, T, dt.time(20), women, scripts)


def reset(cfg, client_id):
    """The seed call logs' legs, calls, misses, handlers, recordings, transcripts, verdicts, day reports, reads and their
    connector actors: every row of both providers, so a build in one configuration replaces the other."""
    from traciora.core.core_db.engine import connect, tenant_dsn

    with connect(tenant_dsn(client_id)) as conn:
        held = [r[0] for r in conn.execute("SELECT DISTINCT interaction_id FROM interactions.call_leg WHERE provider = ANY(%s)"
                                           " AND interaction_id IS NOT NULL", (PROVIDERS,))]
        # Verdicts, lines and day reports are append-only: their delete triggers are off for this transaction alone (the owner may).
        append_only = ("interaction_analysis", "transcript_segment", "phone_day_report")
        for table in append_only:
            conn.execute(f"ALTER TABLE interactions.{table} DISABLE TRIGGER {table}_append_only")
        conn.execute("DELETE FROM interactions.phone_day_report WHERE created_by IN"
                     " (SELECT id FROM core.actor WHERE kind = 'connector' AND actor_key = ANY(%s))", (PROVIDERS,))
        conn.execute("DELETE FROM interactions.interaction_analysis WHERE interaction_id = ANY(%s)", (held,))
        conn.execute("DELETE FROM interactions.transcript_segment WHERE transcript_id IN"
                     " (SELECT id FROM interactions.transcript WHERE interaction_id = ANY(%s))", (held,))
        for table in append_only:
            conn.execute(f"ALTER TABLE interactions.{table} ENABLE TRIGGER {table}_append_only")
        conn.execute("DELETE FROM interactions.transcript WHERE interaction_id = ANY(%s)", (held,))
        conn.execute("DELETE FROM interactions.media_object WHERE interaction_id = ANY(%s)", (held,))
        conn.execute("DELETE FROM interactions.missed_call WHERE interaction_id = ANY(%s)", (held,))
        conn.execute("DELETE FROM interactions.interaction_participant WHERE interaction_id = ANY(%s)", (held,))
        conn.execute("DELETE FROM interactions.call_leg WHERE provider = ANY(%s)", (PROVIDERS,))
        conn.execute("DELETE FROM interactions.interaction WHERE id = ANY(%s)", (held,))
        conn.execute("DELETE FROM interactions.recording_run WHERE provider = ANY(%s)", (PROVIDERS,))
        conn.execute("DELETE FROM core.actor WHERE kind = 'connector' AND actor_key = ANY(%s)", (PROVIDERS,))
        conn.commit()
