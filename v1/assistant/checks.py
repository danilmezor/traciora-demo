"""python v1/assistant/checks.py --cfg en|ru [--client-id demo]: what the assistant step wrote outside the core database
equals what its mapping builds from the seed files, the loaded people and the loaded data (seeder/assistant.py `records`,
its metrics read again): auth.db's `conversations` rows and their chat files (read back through the product's
FileBasedMemory), the jobs (`cron_prompt_jobs`) with their prompts, the runs (`cron_runs`) with their answers and
instructions, and the readers' `brief_seen_at`; that nothing the mapping holds back is stored, and nothing is held back
but for a metric with no data in this slice, the loaded data contradicting it (NOT_IN_V1), or (with its note turns
loaded) a metric with no definition; that no stored text of the step (chat files, titles, prompts, answers,
instructions, the notes' and proposals' sealed texts) carries a template (`{{`); that every note's chat has its
`conversations` row; and that each resolved figure a ledger row states for the same population and window agrees with
it (`AGREES`). The core rows are proved by assistant/checks.sql. Runs in the product's Python, in the install's working
directory. Prints a `HELD` line per item held back, then `ASSISTANT <cfg> PASS ...` or `ASSISTANT <cfg> FAIL ...` with
one line per difference."""
import argparse
import contextlib
import datetime as dt
import json
import os
import sqlite3
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from seeder import assistant, chat_story, ids, inputs, manifest  # noqa: E402


def agreements(cfg, a, resolved):
    """Each resolved figure against the ledger row that states it for the same population and window: (what, holds)."""
    def got(item, slot):
        return [r for r in resolved if r["item"].startswith(item) and r["slot"].startswith("{{=" + slot + "|")]

    out = []
    for r in got("s2-cost#1", "leak.total"):  # the thread's expect
        total = inputs.value("s2.total", cfg)
        out.append((f"s2-cost leak.total {r['value']}: at most s2.total {total}, at least 85 % of it", 0.85 * total <= r["value"] <= total))
    for r in got("s2-discounts#3", "orders.on_walkin"):  # s2: b, every planted discount of F1 on the walk-in record (s2.walkin)
        discounted = got("s2-discounts#2", "orders.discounted")[0]["value"]
        out.append((f"s2-discounts orders.on_walkin {r['value']}: all {discounted} of F1's discounts", r["value"] == discounted))
    for metric, key in (("catalogue.list_price", "s8.price_now"), ("catalogue.price_at_old_hour", "s8.price_quoted")):
        for r in got("s8-prices-source#1", metric):
            out.append((f"s8-prices-source {metric} {r['value']}: {key} {inputs.value(key, cfg)}", r["value"] == inputs.value(key, cfg)))
    unapproved = got("discounts-over-10", "orders.discounted|site=all&min_over=10&approved=no")
    for r in unapproved:  # each Friday list shows the unapproved discounts of its week (s2.west.discounts_after)
        friday = r["at"].date()
        days = [d for d in a["s2_discounts"] if friday - dt.timedelta(friday.weekday()) <= d <= friday]
        out.append((f"discounts-over-10 of {friday}: {r['value']} unapproved, s2.west.discounts_after has {len(days)} that week", r["value"] == len(days)))
    if a["T"].weekday() == 4 and a["T"].time() < dt.time(16):  # eval record A.12 is asked on a Friday before that day's run
        out.append((f"discounts-over-10: {sum(1 for r in unapproved if r['value'])} runs show an unapproved discount, A.12 says two",
                    sum(1 for r in unapproved if r["value"]) == 2))
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cfg", choices=("en", "ru"), required=True)
    parser.add_argument("--client-id", default="demo")
    args = parser.parse_args()
    from traciora.core import thread_db
    from traciora.core.agents import group_cards, pass_details, thread_grant, thread_posts
    from traciora.core.agents.agent_memory import ATTACHMENT_LINEAGE_KEY
    from traciora.core.agents.thread_store import _Transcript
    from traciora.core.attachments.contracts import ConversationRef
    from traciora.core.attachments.service import AttachmentService
    from traciora.core.auth import direct_chats, home as home_auth
    from traciora.core.auth.manager import AuthManager
    from traciora.core.auth.thread_address import Owner, transaction
    from traciora.core.commands.memory import PCOL
    from traciora.core.memory.store import COL
    from traciora.core.security import envelope
    from traciora.core.system_ids import digit_free_id
    from traciora.core.thread_db import reactions
    from traciora.core.tools.workspace.scheduled_tasks import delivery, group_rules, repeating
    from traciora.core.tools.workspace.scheduled_tasks.tasks import read_stored_text

    os.environ["SEED_AT"] = manifest.read(manifest.shop_dsn(args.client_id))["asked"]
    with assistant.mapping(args.cfg, args.client_id) as (conn, c):
        own = assistant.own(args.cfg)
        sealed = [envelope.decrypt(v, COL[k]).decode() for row in conn.execute(
            "SELECT subject_enc, text_enc, why_enc, how_to_apply_enc FROM platform.memory WHERE id = ANY(%s::uuid[])", (own["memory"],))
            for k, v in zip(("subject", "text", "why", "how_to_apply"), row)]
        sealed += [envelope.decrypt(v, PCOL[k]).decode() for row in conn.execute(
            "SELECT subject_enc, text_enc, why_enc, how_to_apply_enc, reason_enc FROM platform.proposal WHERE id = ANY(%s::uuid[])", (own["proposals"],))
            for k, v in zip(("subject", "text", "why", "how_to_apply", "reason"), row) if v is not None]
        sources = [str(r[0]) for r in conn.execute("SELECT source_conversation_id FROM platform.memory WHERE id = ANY(%s::uuid[]) AND scope = 'personal'",
                                                    (own["memory"],))]
        built = assistant.records(c)
        who = c["who"]
    auth, wrong = AuthManager(), []
    held_threads = {digit_free_id("thr", raw=ids.uuid("thread", h["item"].removeprefix("thread "), args.cfg).bytes)
                    for h in built["held"] if h["loaded"] == "nothing"}
    stored_texts = list(sealed)
    for t in built["threads"]:
        owner = Owner(t["person_id"], t["manager_id"])
        sid = t["thread_id"]
        try:
            snap = _Transcript(thread_db.connection, sid, owner).snapshot(sid)
        except Exception as exc:
            wrong.append(f"thread {sid}: missing ({type(exc).__name__})")
            continue
        got_msgs = [r.value() for r in snap.records]
        stored_texts += [snap.title, json.dumps(got_msgs, ensure_ascii=False)]
        if snap.title != t["title"]:
            wrong.append(f"thread {sid}: title {snap.title!r}, not {t['title']!r}")
        if got_msgs != t["payload"]["messages"]:
            wrong.append(f"thread {sid}: messages differ")
        got_meta = {k: snap.metadata.get(k) for k in t["payload"]["metadata"]}
        if got_meta != t["payload"]["metadata"]:
            wrong.append(f"thread {sid}: metadata differs")
    jobs = runs = 0
    with contextlib.closing(sqlite3.connect(auth.db_path)) as db:
        db.row_factory = sqlite3.Row
        for job in built["jobs"]:
            if job["brief"]:
                row = db.execute("SELECT * FROM cron_prompt_jobs WHERE slug LIKE ? AND created_by = ? AND name = ?",
                                 (job["slug"] + "%", job["owner"], job["name"])).fetchone()
                if row is None or row["cron_expr"] != job["cron_expr"] or read_stored_text(auth, row["prompt_text"]) != job["prompt"] or row["output_kind"] != "store":
                    wrong.append(f"job {job['key']}: {'differs' if row else 'missing'}")
                    continue
                jobs += 1
                stored_texts.append(read_stored_text(auth, row["prompt_text"]))
                for r in job["runs"]:
                    got = db.execute("SELECT * FROM cron_runs WHERE id = ?", (r["id"],)).fetchone()
                    fields = {k: v for k, v in r.items() if k not in ("key", "id", "answer", "instruction")}
                    if got is None or {k: got[k] for k in fields} != fields or got["task_slug"] != row["slug"] or got["owner_id"] != job["owner"] or (
                            "instruction" in r and (read_stored_text(auth, got["answer_enc"]) if got["answer_enc"] else None,
                                                    read_stored_text(auth, got["instruction_enc"])) != (r["answer"], r["instruction"])):
                        wrong.append(f"run {r['id']} of {job['key']}: {'differs' if got else 'missing'}")
                    else:
                        runs += 1
                        stored_texts += [read_stored_text(auth, got[k]) for k in ("answer_enc", "instruction_enc") if got[k]]
                if job["seen"] and auth.brief_seen(job["owner"]) != job["seen"]:
                    wrong.append(f"brief_seen_at of {job['key']}: {auth.brief_seen(job['owner'])}, not {job['seen']}")
                continue
            owner = Owner(job["person_id"], job["owner"])
            found = repeating.definitions(owner, sid=job["thread_id"])
            if len(found) != 1 or found[0]["name"] != job["name"] or found[0]["prompt"] != job["prompt"] or found[0]["timetable"] != job["cron_expr"]:
                wrong.append(f"job {job['key']}: {'differs' if found else 'missing'}")
                continue
            jobs += 1
            stored_texts.append(found[0]["prompt"])
            got_runs = list(reversed((delivery.runs(owner, found[0]["id"]) or {}).get("runs") or []))
            if len(got_runs) != len(job["runs"]):
                wrong.append(f"runs of {job['key']}: {len(got_runs)}, not {len(job['runs'])}")
                continue
            for r, got in zip(job["runs"], got_runs):
                want_state = {"ok": "answered", "failed": "failed", "skipped": "skipped"}[r["status"]]
                if got["status"] != want_state or got["instruction"] != r["instruction"] or got["answer"] != r.get("answer"):
                    wrong.append(f"run of {job['key']}: differs")
                else:
                    runs += 1
                    stored_texts += [x for x in (got["answer"], got["instruction"]) if x]
    owner_of = lambda slot: Owner(who[slot]["person"], who[slot]["account"])  # noqa: E731
    rank_by_manager = {w["account"]: w["rank"] for s, w in who.items() if s != "agent"}
    for g in built["group_chats"]:
        founder = owner_of(g["founder"])
        snap = _Transcript(thread_db.connection, g["thread_id"], founder).snapshot(g["thread_id"])
        story_own = chat_story.own_ids(args.cfg)
        story_data = chat_story.load(args.cfg)
        if not snap.is_group or snap.title != g["title"] or len(snap.visible) != len(g["posts"]) + 5:
            wrong.append(f"group chat {g['key']}: differs (visible={len(snap.visible)}, want={len(g['posts']) + 5})")
        else:
            added = snap.visible[len(g["posts"]):]
            photo_rec, quote_rec, file_rec, q_rec, a_rec = added
            photo_val = photo_rec.value()
            file_val = file_rec.value()
            att_service = AttachmentService()
            for label, rec_val, want_id, owner_slot in (
                ("photo", photo_val, story_own["attachments"][0], story_data["group"]["photo_post"]["slot"]),
                ("file", file_val, story_own["attachments"][1], story_data["group"]["file_post"]["slot"]),
            ):
                got_ids = (rec_val.get("additional_kwargs") or {}).get(ATTACHMENT_LINEAGE_KEY) or []
                if got_ids != [want_id]:
                    wrong.append(f"group chat {g['key']}: {label} attachment ids {got_ids!r} != [{want_id!r}]")
                else:
                    ref = ConversationRef("group", g["thread_id"], owner_of(owner_slot).manager_id)
                    att = att_service.get(want_id, ref)
                    if not att.readable or att.linkage.value != "linked":
                        wrong.append(f"group chat {g['key']}: {label} attachment {want_id} not readable/linked")
                    stored_texts.append(att.filename)
            with transaction(thread_db.connection) as cur:
                from traciora.core.agents import thread_projection
                from traciora.core.common.thread_visibility import ReaderAccess

                f_slot = g["founder"]
                f_access = ReaderAccess(
                    person_id=founder.person_id,
                    manager_id=founder.manager_id,
                    rank=who[f_slot]["rank"],
                    sites=frozenset(who[f_slot]["sites"]),
                )
                reader_facts = thread_projection.load_context(
                    cur, g["thread_id"], founder,
                    group_publication=snap.group_publication,
                    record_ids=[photo_rec.record_id],
                    reader_access=f_access,
                )
                quotes = thread_posts.read_quotes(
                    cur, g["thread_id"], founder, founder, snap.group_publication, [quote_rec.record_id],
                    reader_facts=reader_facts,
                )
                mentions = thread_posts.read_mentions(cur, g["thread_id"], [quote_rec.record_id, q_rec.record_id])
                react_map = reactions.summaries(cur, g["thread_id"], founder.person_id, [photo_rec.record_id])
                card_map = group_cards.read(cur, g["thread_id"], founder, [a_rec.record_id])
            q_item = quotes.get(quote_rec.record_id)
            if q_item is None or not q_item.visible or q_item.quoted_record_id != photo_rec.record_id:
                wrong.append(f"group chat {g['key']}: quote reply missing or wrong target")
            else:
                stored_texts.append(q_item.text or "")
            if not any(m.kind == "person" and str(m.person_id) == who[story_data["group"]["quote_reply"]["mention_slot"]]["person"]
                       for m in mentions.get(quote_rec.record_id, ())):
                wrong.append(f"group chat {g['key']}: person mention missing on quote reply")
            if not any(m.kind == "assistant" for m in mentions.get(q_rec.record_id, ())):
                wrong.append(f"group chat {g['key']}: assistant mention missing on question")
            chips = react_map.get(photo_rec.record_id, [])
            if not any(ch["emoji"] == story_data["group"]["reaction"]["emoji"] and ch["count"] >= 1 for ch in chips):
                wrong.append(f"group chat {g['key']}: reaction missing on photo post")
            cards = card_map.get(a_rec.record_id, ())
            if len(cards) != 1 or cards[0].status != "done" or (cards[0].result or {}).get("task_id") != story_own["card_id"]:
                wrong.append(f"group chat {g['key']}: settled group task card missing or wrong")
            else:
                stored_texts.append(json.dumps(cards[0].request, ensure_ascii=False))
            stored_texts += [json.dumps(r.value(), ensure_ascii=False) for r in added]
        with transaction(thread_db.connection) as cur:
            grant = thread_grant.get_grant(cur, g["thread_id"])
        if grant is None or not grant.assistant_present or grant.grant_rank != g["grant_rank"]:
            wrong.append(f"group chat {g['key']}: assistant grant differs")
        listed = group_rules.listing(thread_db.connection, founder, g["thread_id"], rank_by_manager.get) or []
        if len(listed) != (1 if g.get("task") else 0):
            wrong.append(f"group chat {g['key']}: expected group scheduled task")
    # Home thread: finished longer job + unread check-in
    story_own = chat_story.own_ids(args.cfg)
    story_data = chat_story.load(args.cfg)
    slot4 = owner_of(story_data["home_checkin"]["owner_slot"])
    home_sid = story_own["home_thread_id"]
    with transaction(thread_db.connection) as cur:
        cur.execute("SELECT thread_id FROM chat.home WHERE person_id = %s AND manager_id = %s",
                    (slot4.person_id, slot4.manager_id))
        hrow = cur.fetchone()
    if hrow is None or hrow["thread_id"] != home_sid:
        wrong.append(f"home thread: missing or wrong id (got {hrow})")
    else:
        hsnap = _Transcript(thread_db.connection, home_sid, slot4).snapshot(home_sid)
        if len(hsnap.visible) != 3:
            wrong.append(f"home thread: expected 3 visible messages, got {len(hsnap.visible)}")
        else:
            job_q, job_a, checkin = hsnap.visible
            job_activity = (job_a.value().get("additional_kwargs") or {}).get("activity") or {}
            if len(job_activity.get("jobs") or ()) != len(story_data["long_job"]["jobs"]) or not job_activity.get("jobs_total"):
                wrong.append("home thread: finished side-job record missing or wrong count")
            hc_kwargs = checkin.value().get("additional_kwargs") or {}
            if hc_kwargs.get("pass_id") != story_own["pass_id"]:
                wrong.append("home thread: check-in pass_id mismatch")
            with transaction(thread_db.connection) as cur:
                if not pass_details.still_current(cur, slot4, home_sid, uuid.UUID(story_own["pass_id"])):
                    wrong.append("home thread: check-in subject is not still_current")
                pdet = pass_details.read(cur, slot4, uuid.UUID(story_own["pass_id"]))
                if not pdet or len(pdet.get("tools") or ()) != len(story_data["home_checkin"]["tools"]):
                    wrong.append("home thread: pass_details missing or wrong tool count")
            stored_texts += [json.dumps(r.value(), ensure_ascii=False) for r in hsnap.visible]
        with transaction(thread_db.connection) as cur:
            cur.execute(
                "SELECT 1 FROM chat.thread_member WHERE thread_id = %s AND person_id = %s"
                " AND replied_at IS NOT NULL AND (read_at IS NULL OR read_at < replied_at)",
                (home_sid, slot4.person_id),
            )
            if cur.fetchone() is None:
                wrong.append("home thread: check-in should be unread for slot 4")
    # Board card created by chat_story
    from traciora.core.core_db.engine import connect, tenant_dsn
    with connect(tenant_dsn(args.client_id)) as core_conn:
        card_row = core_conn.execute(
            "SELECT owner_id::text, due_local, location_id::text FROM work.work_item WHERE id = %s",
            (story_own["card_id"],),
        ).fetchone()
        if card_row is None:
            wrong.append(f"chat_story board card {story_own['card_id']}: missing from work.work_item")
        elif card_row[0] != who[story_data["group"]["board_card"]["owner_slot"]]["person"]:
            wrong.append(f"chat_story board card: wrong owner {card_row[0]}")
    for d in built["direct_chats"]:
        owner, peer = owner_of(d["owner"]), owner_of(d["peer"])
        pairs = direct_chats.published_pairs(thread_db.connection, owner)
        if pairs.get(peer.person_id) != d["thread_id"]:
            wrong.append(f"direct chat {d['key']}: missing from published_pairs")
        snap = _Transcript(thread_db.connection, d["thread_id"], owner).snapshot(d["thread_id"])
        if len(snap.visible) != len(d["posts"]):
            wrong.append(f"direct chat {d['key']}: posts differ")
    with transaction(thread_db.connection) as cur:
        for sid in held_threads:
            cur.execute("select 1 from chat.address where id=%s", (sid,))
            if cur.fetchone():
                wrong.append(f"thread {sid} is stored, but held back")
        want_tids = {s: digit_free_id("thr", raw=uuid.UUID(s).bytes) for s in sources}
        cur.execute("select id from chat.address where id = any(%s)", (list(want_tids.values()),))
        present = {r["id"] for r in cur.fetchall()}
    unlinked = [s for s, tid in want_tids.items() if tid not in present]
    if unlinked:
        wrong.append(f"{len(unlinked)} notes name a chat with no chat.address row: {unlinked[:3]}")
    templated = sum(1 for text in stored_texts if "{{" in text)
    if templated:
        wrong.append(f"{templated} stored texts carry a template")
    for h in built["held"]:
        print(f"HELD {h['item']}: {h['kind']} {h['why']} (loaded: {h['loaded']})")
        if not (h["kind"] in ("slice", "not in v1") or h["kind"] == "undefined" and h["loaded"] == "its note turns alone"):
            wrong.append(f"{h['item']} is held back for a reason not ruled: {h['kind']} {h['why']}")
    agree = 0
    for what, holds in agreements(args.cfg, c["a"], built["resolved"]):
        agree += holds
        if not holds:
            wrong.append(f"differs: {what}")
    want = sum(len(j["runs"]) for j in built["jobs"])
    line = (f"threads={len(built['threads'])} jobs={jobs}/{len(built['jobs'])} runs={runs}/{want} "
            f"seen={sum(1 for j in built['jobs'] if j['seen'])} slots={len(built['resolved'])} agree={agree} "
            f"texts={len(stored_texts)} held={len(built['held'])} ({', '.join(h['item'] for h in built['held'])})")
    print(f"ASSISTANT {args.cfg} {'FAIL' if wrong else 'PASS'} {line}")
    for problem in wrong:
        print(f"  {problem}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
