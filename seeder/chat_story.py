"""The rich staff-chat story seeded on top of `seeder.assistant` from `v1/assistant/<cfg>/chat_story.json`.

Adds three things in both configurations (`en`, `ru`):
1. Continuation of the seeded group chat ("East Main front desk" / "Приёмка на Московском") the same morning,
   strictly before its earliest deadline and before T:
   - a photo post of a parts delivery slip (generated deterministically with Pillow, PNG under 150 kB, referencing a
     supplier from `v1/vendors.json` and parts from `v1/catalogue.json`) with one line short;
   - a reply quoting that photo post and @mentioning a colleague;
   - a reaction from a third member on the photo post;
   - a file post reusing the seed's own `team/the-call-in-eight-moves.pptx` rendered through
     `seeder.office_documents.slide_deck`;
   - a question mentioning `@assistant`, the assistant's answer, and a settled `create_task` card (`chat.group_card`)
     pointing to a real `work.work_item` row on the demo's board (same title, owner, site and due time).
2. A finished longer side job in slot 4's own Home assistant chat (`chat.home`), whose figures and outcomes are
   resolved from `v1/assistant/metrics.sql` via `assistant.fill()`.
3. An unread Home check-in from the assistant in slot 4's own Home assistant chat, asking one answerable question
   about slot 16's real open shift requests (R50, R51) at T, with `pass_record` / `pass_subject` / `job_slot`.

Written through the product's own writers wherever one exists: `thread_posts.write_post`,
`thread_posts.record_question_metadata`, `thread_records.append_entry`, `reactions.change`,
`AttachmentIndex.reserve` + `AttachmentService._store_reservation` / `_validate_and_release` / `link`,
`commands.work.upsert_work_item` / `assign_work_item`, `group_cards._seal`, `job_records.shown_sources` / `plan`,
`pass_details.seal` / `remember`, `pass_checks.observed`, `CREATE_TASK_DECISION`, `validate_answer`.

Direct writes, each because no product writer takes a past instant, a deterministic id or a settled historical state:
- `AttachmentIndex.reserve(..., attachment_id=...)` with `_store_reservation`/`_validate_and_release`:
  `AttachmentService.ingest` draws a random `new_attachment_id()` so repeated builds would not keep the same id.
- `chat.group_card` insert: `group_cards.Raised.publish` only inserts `waiting` cards inside a live run with
  `now() + 48h`, and `group_answering.answer` executes a live tool call; no writer seals a settled historical card.
- `chat.address` / `chat.thread` / `chat.thread_member` / `chat.home` creation for slot 4's Home chat:
  `core.auth.home.ensure` returns `None` when `TRACIORA_PERSISTENT_ASSISTANT_ENABLED` is off in tenant settings and
  draws a random `new_thread_id()`. Creating with `ids.uuid("home", "4", cfg)` keeps ids stable across rebuilds.
- `chat.job_slot` + `chat.pass_record` + `chat.home.current_subjects_enc` + `chat.thread.pass_told_at`:
  `job_slots.due_pass` / `pass_run.PassRun.publish` only run inside a live scheduler pass with `passes_enabled()`.
- Backdating `chat.thread.created_at`, `chat.entry.created_at`, `chat.thread_member.{joined_at,replied_at,read_at}`,
  and `work.work_item.created_at`: no writer accepts a past timestamp.
- `reset` removes attachment rows directly (after `BlobStore.delete`) because `AttachmentService.delete` leaves a
  tombstone row, and removes `chat.group_card`, `chat.message_quote`, `chat.pass_record`, `chat.pass_subject`,
  `chat.home`, and the seeded `work.work_item` row.
"""
from __future__ import annotations

import base64
import contextlib
import datetime as dt
import hashlib
import io
import json
import re
import sqlite3
from pathlib import Path

from seeder import binaries, ids, inputs, office_documents

UTC = dt.timezone.utc
GAP = dt.timedelta(seconds=90)
SLIP_KEY = "delivery-slip"
DOC_KEY = "call-guide-pptx"
FONT_REGULAR = (
    "/usr/share/fonts/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)
FONT_BOLD = (
    "/usr/share/fonts/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)
SLIP_MIME = "image/png"
PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
MAX_SLIP_BYTES = 150_000


def load(cfg: str) -> dict:
    return inputs.load(f"assistant/{cfg}/chat_story.json")


def attachment_id(cfg: str, key: str) -> str:
    """Deterministic `att_` id matching `core.attachments.contracts.ID_PATTERN`."""
    raw = hashlib.sha256(ids.name("attachment", key, cfg).encode("utf-8")).digest()[:12]
    return "att_" + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def own_ids(cfg: str) -> dict:
    """Every id `chat_story` owns in one configuration (`reset` cleans both)."""
    from traciora.core.system_ids import digit_free_id

    data = load(cfg)
    home_uuid = ids.uuid("home", data["home_checkin"]["owner_slot"], cfg)
    return {
        "home_thread_id": digit_free_id("thr", raw=home_uuid.bytes),
        "home_uuid": str(home_uuid),
        "card_id": str(ids.uuid("chat-story-card", data["group"]["board_card"]["key"], cfg)),
        "group_card_id": str(ids.uuid("group-card", data["group"]["board_card"]["key"], cfg)),
        "attachments": [attachment_id(cfg, SLIP_KEY), attachment_id(cfg, DOC_KEY)],
        "job_turn_id": str(ids.uuid("home-job-turn", "slot4-week-check", cfg)),
        "checkin_turn_id": str(ids.uuid("home-checkin-turn", "slot4-r50", cfg)),
        "pass_id": str(ids.uuid("home-pass", "slot4-r50", cfg)),
        "question_turn_id": str(ids.uuid("group-q-turn", data["group"]["board_card"]["key"], cfg)),
    }


def _font(candidates: tuple[str, ...], size: int):
    from PIL import ImageFont

    for path in candidates:
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def render_slip_png(cfg: str, slip_date: dt.date) -> bytes:
    """Draw a printed parts delivery slip lying on a shop counter (deterministic PNG, < 150 kB)."""
    from PIL import Image, ImageDraw

    data = load(cfg)["slip"]
    vendor = next(v for v in inputs.load("vendors.json")[cfg] if v["id"] == data["vendor_id"])

    w, h = 920, 620
    bg = Image.new("RGB", (w, h), (196, 186, 170))
    desk = ImageDraw.Draw(bg)
    # Subtle wood/counter horizontal grain bands (deterministic, no randomness).
    for y in range(0, h, 4):
        shade = 190 + ((y * 7) % 15) - 7
        desk.line([(0, y), (w, y)], fill=(shade, shade - 10, shade - 25), width=2)
    desk.line([(0, 44), (w, 44)], fill=(166, 155, 139), width=1)
    desk.line([(0, h - 52), (w, h - 52)], fill=(166, 155, 139), width=1)

    pw, ph = 780, 500
    paper = Image.new("RGBA", (pw, ph), (252, 250, 245, 255))
    d = ImageDraw.Draw(paper)
    f_title = _font(FONT_BOLD, 28)
    f_head = _font(FONT_BOLD, 19)
    f_bold = _font(FONT_BOLD, 15)
    f_text = _font(FONT_REGULAR, 15)
    f_small = _font(FONT_REGULAR, 13)
    ink = (28, 36, 40)
    muted = (96, 106, 112)
    rule = (196, 202, 204)
    accent = (20, 76, 72)
    alert = (176, 42, 42)
    alert_bg = (252, 232, 230)

    # Outer paper border & header band.
    d.rectangle([0, 0, pw - 1, ph - 1], outline=(210, 206, 196), width=2)
    d.rectangle([0, 0, pw, 10], fill=accent)

    # Supplier header.
    vendor_title = f"{vendor['name']}, {vendor['legal_form']}" if cfg == "en" else f"{vendor['legal_form']} «{vendor['name']}»"
    d.text((34, 28), vendor_title, fill=accent, font=f_head)
    d.text((34, 54), f"{vendor['city']}  ·  {vendor['phone']}", fill=muted, font=f_small)
    d.text((pw - 34, 26), data["title"], fill=ink, font=f_title, anchor="ra")
    slip_date_text = slip_date.strftime("%Y-%m-%d") if cfg == "en" else slip_date.strftime("%d.%m.%Y")
    d.text((pw - 34, 62), f"{'#' if cfg == 'en' else '№ '}{data['slip_no']}  ·  {slip_date_text}", fill=muted, font=f_small, anchor="ra")

    d.line([(34, 92), (pw - 34, 92)], fill=ink, width=2)
    to_label = "To: " if cfg == "en" else "Получатель: "
    d.text((34, 106), to_label + data["delivered_to"], fill=ink, font=f_text)

    # Table header.
    ty = 148
    xs = (34, 152, 466, 536, 606, pw - 34)
    d.rectangle([xs[0], ty, xs[-1], ty + 36], fill=(232, 240, 238))
    d.line([(xs[0], ty), (xs[-1], ty)], fill=accent, width=2)
    d.line([(xs[0], ty + 36), (xs[-1], ty + 36)], fill=accent, width=1)
    aligns = ("la", "la", "ma", "ma", "la")
    col_x = (xs[0] + 10, xs[1] + 10, (xs[2] + xs[3]) // 2, (xs[3] + xs[4]) // 2, xs[4] + 10)
    for label, x, anchor in zip(data["columns"], col_x, aligns):
        d.text((x, ty + 9), label, fill=accent, font=f_bold, anchor=anchor)

    # Rows.
    ry = ty + 36
    row_h = 54
    for line in data["lines"]:
        is_short = bool(line.get("short"))
        if is_short:
            d.rectangle([xs[0], ry + 1, xs[-1], ry + row_h - 1], fill=alert_bg)
        d.line([(xs[0], ry + row_h), (xs[-1], ry + row_h)], fill=rule, width=1)
        d.text((xs[0] + 10, ry + 17), line["part_number"], fill=alert if is_short else ink, font=f_bold)
        d.text((xs[1] + 10, ry + 17), line["description"], fill=ink, font=f_text)
        d.text(((xs[2] + xs[3]) // 2, ry + 17), str(line["ordered"]), fill=ink, font=f_text, anchor="ma")
        d.text(((xs[3] + xs[4]) // 2, ry + 17), str(line["delivered"]), fill=alert if is_short else ink, font=f_bold if is_short else f_text, anchor="ma")
        d.text((xs[4] + 10, ry + 17), line["note"], fill=alert if is_short else muted, font=f_bold if is_short else f_small)
        ry += row_h

    # Hand-circled mark simulation (printed stamp rectangle around short note).
    short_idx = next((i for i, row in enumerate(data["lines"]) if row.get("short")), None)
    if short_idx is not None:
        sy = ty + 36 + short_idx * row_h
        d.rectangle([xs[4] + 4, sy + 8, xs[-1] - 6, sy + row_h - 8], outline=alert, width=2)

    # Footer note & pen-line signoff box.
    fy = ry + 34
    d.rectangle([34, fy, pw - 34, fy + 48], fill=(246, 244, 238), outline=rule, width=1)
    d.text((48, fy + 15), data["footer"], fill=alert, font=f_bold)

    sign_label = "Checked at counter: ______________________" if cfg == "en" else "Принял на приёмке: ______________________"
    d.text((34, ph - 48), sign_label, fill=muted, font=f_small)
    copies_label = "Copy 1 / Shop" if cfg == "en" else "Экз. 1 / Сервис"
    d.text((pw - 34, ph - 48), copies_label, fill=muted, font=f_small, anchor="ra")

    # Drop shadow + slight angle for realistic counter-photo feel.
    shadow = Image.new("RGBA", (pw + 18, ph + 18), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rectangle([12, 14, pw + 12, ph + 14], fill=(60, 54, 46, 75))
    rotated_shadow = shadow.rotate(1.1, resample=Image.BICUBIC, expand=True)
    rotated_paper = paper.rotate(1.1, resample=Image.BICUBIC, expand=True)
    ox = (w - rotated_paper.width) // 2
    oy = (h - rotated_paper.height) // 2
    canvas = bg.convert("RGBA")
    canvas.alpha_composite(rotated_shadow, (ox - 6, oy - 4))
    canvas.alpha_composite(rotated_paper, (ox, oy))

    buf = io.BytesIO()
    out = canvas.convert("RGB").quantize(colors=64, method=Image.Quantize.MEDIANCUT)
    out.save(buf, format="PNG", optimize=True)
    raw = buf.getvalue()
    if len(raw) > MAX_SLIP_BYTES:
        raise ValueError(f"delivery slip PNG is {len(raw)} bytes (limit {MAX_SLIP_BYTES})")
    return raw


def render_call_guide_pptx(cfg: str, a: dict) -> bytes:
    """Reuse `seeder.office_documents.slide_deck` on the seed's date-resolved `_binaries.md` slides."""
    from seeder import tenant

    draft = (inputs.SEED / "kb" / cfg / "_binaries.md").read_text(encoding="utf-8")
    documents = binaries._documents(tenant.fill(draft, cfg, a, "_binaries.md"))
    slides = binaries._numbered(documents[load(cfg)["group"]["file_post"]["source_doc"]], binaries.SLIDE, 10)
    return office_documents.slide_deck([(match[2], body.splitlines()) for match, body in slides], cfg)


def _store_attachment(service, ref, *, att_id: str, filename: str, declared_mime: str, data: bytes,
                      uploaded_by: str, idempotency_key: str, turn_key: str, created_at: float) -> str:
    """Store bytes through the product's reservation/validation/linking pipeline with a deterministic id."""
    from traciora.core.attachments.contracts import Source

    reservation = service.index.reserve(
        ref,
        filename=filename,
        source=Source.UPLOAD,
        attachment_id=att_id,
        idempotency_key=idempotency_key,
        uploaded_by=uploaded_by,
        declared_mime=declared_mime,
        now=created_at,
        size=len(data),
    )
    record = reservation.record
    if reservation.fresh:
        stored, verdict = service._store_reservation(
            record.attachment_id,
            io.BytesIO(data),
            filename,
            declared_mime,
            lock_held=False,
        )
        record = service._validate_and_release(stored, verdict)
    if record.linkage.value != "linked":
        service.link(ref, [record.attachment_id], turn_key)
    return record.attachment_id


def plan(cfg: str, c: dict, group: dict) -> dict:
    """Pure plan of the story's texts, timings and resolved metric slots (no database writes)."""
    from seeder import assistant

    data = load(cfg)
    g = data["group"]
    g_last = group["posts"][-1]["at"]
    g_day = group["at"].astimezone(c["home"]).date()
    due_hm = g["board_card"]["due_time"]
    due_local = dt.datetime.combine(g_day, dt.time(*map(int, due_hm.split(":"))))
    place = next(p for p in inputs.load(f"tenant/roles-and-places.{cfg}.json")["places"] if p["key"] == g["board_card"]["site"])

    lj = data["long_job"]
    lj_owner = c["who"][lj["owner_slot"]]
    lj_start = c["T"] - dt.timedelta(hours=lj["hours_before_t"])
    lj_end = lj_start + dt.timedelta(seconds=lj["duration_seconds"])
    lj_resolved = assistant.fill(c, lj["answer"], lj_end.astimezone(lj_owner["zone"]).date(), "chat-story:long-job", lj_end, lj_owner["zone"])
    lj_jobs = []
    for job in lj["jobs"]:
        outcome = assistant.fill(c, job["outcome"], lj_end.astimezone(lj_owner["zone"]).date(), f"chat-story:long-job:{job['id']}", lj_end, lj_owner["zone"])
        lj_jobs.append({**job, "outcome": outcome})

    hc = data["home_checkin"]
    hc_owner = c["who"][hc["owner_slot"]]
    hc_at = c["T"] - dt.timedelta(minutes=hc["minutes_before_t"])
    week_off = assistant.date_text(cfg, c["a"]["week_off"], "day" if cfg == "en" else "date_gen")
    hc_text = assistant.fill(c, hc["text"].replace("{week_off}", week_off), hc_at.astimezone(hc_owner["zone"]).date(), "chat-story:home-checkin", hc_at, hc_owner["zone"])

    card = g["board_card"]
    owner_name = c["names"][str(ids.uuid("person", card["owner_slot"], cfg))]
    answer_text = g["assistant_answer"]["text"].format(
        title=card["title"],
        owner=owner_name,
        due_date=assistant.date_text(cfg, g_day, "day" if cfg == "en" else "date_gen"),
        due_time=assistant.clock_text(cfg, due_local),
        site=place["name"],
    )
    return {
        "group_day": g_day,
        "photo_at": g_last + dt.timedelta(minutes=2),
        "quote_at": g_last + dt.timedelta(minutes=4),
        "file_at": g_last + dt.timedelta(minutes=6),
        "question_at": g_last + dt.timedelta(minutes=8),
        "answer_at": g_last + dt.timedelta(minutes=9),
        "due_local": due_local,
        "due_tz": place["tz"],
        "site_name": place["name"],
        "owner_name": owner_name,
        "answer_text": answer_text,
        "long_job": {
            "owner_slot": lj["owner_slot"],
            "request": lj["request"],
            "together": lj["together"],
            "started_at": lj_start,
            "ended_at": lj_end,
            "answer": lj_resolved,
            "jobs": lj_jobs,
            "took_ms": lj["duration_seconds"] * 1000,
        },
        "home_checkin": {
            "owner_slot": hc["owner_slot"],
            "at": hc_at,
            "text": hc_text,
            "subject": dict(hc["subject"]),
            "tools": list(hc["tools"]),
        },
        "data": data,
    }


def _create_board_card(conn, cfg: str, card_id: str, card_cfg: dict, due_local: dt.datetime, due_tz: str,
                       created_at: dt.datetime, who: dict, group_thread_id: str) -> tuple[str, str]:
    """Create the real `work.work_item` row via `commands.work` and return `(site_id, state_name)`."""
    from traciora.core.commands import work
    from traciora.core.commands.activity import Trace
    from traciora.core.security import tenant_binding
    from traciora.core.tools.workspace.shared import WORK_ITEM_ORIGIN, _origin_ref

    site_id = conn.execute(
        "SELECT l.id::text FROM core.location l JOIN core.location_alias a ON a.location_id = l.id"
        " WHERE a.namespace = 'config_key' AND a.value = %s",
        (card_cfg["site"],),
    ).fetchone()[0]
    asker_actor = who[card_cfg["asker_slot"]]["actor"]
    owner_person = who[card_cfg["owner_slot"]]["person"]
    trace = Trace(via="agent")
    with tenant_binding.at(created_at):
        work.upsert_work_item(
            conn,
            asker_actor,
            card_id,
            trace=trace,
            kind="task",
            priority=card_cfg["priority"],
            title_enc=card_cfg["title"],
            description_enc=card_cfg["description"],
            reason_text_enc=card_cfg["reason"],
            location_id=site_id,
            due_local=due_local,
            due_tz=due_tz,
            origin=WORK_ITEM_ORIGIN[trace.via],
            origin_ref=_origin_ref(group_thread_id),
            created_as=asker_actor,
        )
        conn.execute("UPDATE work.work_item SET created_at = %s WHERE id = %s", (created_at, card_id))
        work.assign_work_item(conn, asker_actor, card_id, owner_person, trace=trace)
    state_name = conn.execute(
        "SELECT s.name FROM work.work_item w JOIN work.work_state s ON s.id = w.state_id WHERE w.id = %s",
        (card_id,),
    ).fetchone()[0]
    return site_id, state_name


def _write_group_continuation(c: dict, group: dict, planned: dict, own: dict, board_card_state: tuple[str, str]) -> int:
    """Append photo post, quote+mention reply, reaction, file post, `@assistant` Q/A and settled task card."""
    from uuid import UUID

    from langchain_core.messages import AIMessage, HumanMessage
    from traciora.core import thread_db
    from traciora.core.agents import group_cards, thread_posts, thread_records
    from traciora.core.agents.agent_memory import ATTACHMENT_LINEAGE_KEY
    from traciora.core.agents.attachment_boundary import ATTACHED_FILES_KEY
    from traciora.core.agents.thread_store import _Transcript
    from traciora.core.attachments.contracts import ConversationRef
    from traciora.core.attachments.service import AttachmentService
    from traciora.core.auth.thread_address import Owner, transaction
    from traciora.core.common.turn_id import TURN_ID_KEY
    from traciora.core.human_decision import validate_answer
    from traciora.core.thread_db import reactions
    from traciora.core.tools.workspace.board.decisions import CREATE_TASK_DECISION

    cfg, who = c["cfg"], c["who"]
    data = planned["data"]
    g_cfg = data["group"]
    sid = group["thread_id"]
    owner_of = lambda slot: Owner(who[slot]["person"], who[slot]["account"])  # noqa: E731
    founder = owner_of(group["founder"])

    service = AttachmentService()
    slip_bytes = render_slip_png(cfg, planned["group_day"])
    pptx_bytes = render_call_guide_pptx(cfg, c["a"])

    photo_owner = owner_of(g_cfg["photo_post"]["slot"])
    photo_ref = ConversationRef("group", sid, photo_owner.manager_id)
    slip_att = _store_attachment(
        service, photo_ref,
        att_id=own["attachments"][0],
        filename=data["slip"]["filename"],
        declared_mime=SLIP_MIME,
        data=slip_bytes,
        uploaded_by=photo_ref.actor_login,
        idempotency_key=f"seed:{cfg}:{SLIP_KEY}",
        turn_key=f"seed-post-{SLIP_KEY}",
        created_at=planned["photo_at"].timestamp(),
    )

    file_owner = owner_of(g_cfg["file_post"]["slot"])
    file_ref = ConversationRef("group", sid, file_owner.manager_id)
    pptx_att = _store_attachment(
        service, file_ref,
        att_id=own["attachments"][1],
        filename=g_cfg["file_post"]["filename"],
        declared_mime=PPTX_MIME,
        data=pptx_bytes,
        uploaded_by=file_ref.actor_login,
        idempotency_key=f"seed:{cfg}:{DOC_KEY}",
        turn_key=f"seed-post-{DOC_KEY}",
        created_at=planned["file_at"].timestamp(),
    )

    card_cfg = g_cfg["board_card"]
    site_id, state_name = board_card_state
    card_uuid = UUID(own["group_card_id"])
    asker = owner_of(card_cfg["asker_slot"])
    answered_by = owner_of(card_cfg["answered_by_slot"])
    due_iso = planned["due_local"].strftime("%Y-%m-%dT%H:%M")
    call_args = {
        "title": card_cfg["title"],
        "due": due_iso,
        "owner": str(who[card_cfg["owner_slot"]]["person"]),
        "site": site_id,
        "description": card_cfg["description"],
        "priority": card_cfg["priority"],
    }
    known = {
        "asker": str(asker.person_id),
        "owner_id": str(who[card_cfg["owner_slot"]]["person"]),
        "site": site_id,
        "labels": {
            site_id: planned["site_name"],
            str(who[card_cfg["owner_slot"]]["person"]): planned["owner_name"],
        },
    }
    request = CREATE_TASK_DECISION.request(str(card_uuid), "create_task", call_args, known)
    answer_payload = validate_answer(request, {"answer": "create"})
    result_payload = {
        "task_id": own["card_id"],
        "title": card_cfg["title"],
        "state": state_name,
        "due": due_iso,
        "priority": card_cfg["priority"],
        "owner": planned["owner_name"],
        "owner_id": str(who[card_cfg["owner_slot"]]["person"]),
        "site": planned["site_name"],
        "description": card_cfg["description"],
        "reason": card_cfg["reason"],
        "participants": [],
    }
    card_sealed = group_cards._seal(
        founder, sid, "card", card_uuid,
        {"request": request, "args": call_args, "versions": {}, "basis": {"facts": []}, "locale": cfg},
    )
    answer_sealed = group_cards._seal(
        founder, sid, "answer", card_uuid,
        {"answer": answer_payload, "changed": []},
    )
    result_sealed = group_cards._seal(founder, sid, "result", card_uuid, result_payload)

    q_turn = own["question_turn_id"]
    with transaction(thread_db.connection) as cur:
        # 1. Photo post
        photo_written = thread_posts.write_post(
            cur, sid, photo_owner, g_cfg["photo_post"]["text"],
            additional_kwargs={
                "timestamp": planned["photo_at"].isoformat(),
                ATTACHMENT_LINEAGE_KEY: [slip_att],
                ATTACHED_FILES_KEY: [slip_att],
            },
        )
        # 2. Reply quoting the photo post + @mentioning a colleague
        from traciora.core.agents import thread_projection
        from traciora.core.common.thread_visibility import ReaderAccess

        reply_slot = g_cfg["quote_reply"]["slot"]
        reply_owner = owner_of(reply_slot)
        cur.execute("SELECT group_publication FROM chat.thread WHERE id = %s", (sid,))
        group_pub = int(cur.fetchone()["group_publication"])
        reply_access = ReaderAccess(
            person_id=reply_owner.person_id,
            manager_id=reply_owner.manager_id,
            rank=who[reply_slot]["rank"],
            sites=frozenset(who[reply_slot]["sites"]),
        )
        reader_facts = thread_projection.load_context(
            cur, sid, reply_owner,
            group_publication=group_pub,
            record_ids=(photo_written.record.record_id,),
            reader_access=reply_access,
        )
        quote_written = thread_posts.write_post(
            cur, sid, reply_owner, g_cfg["quote_reply"]["text"],
            mentions=[thread_posts.MentionTarget.person(who[g_cfg["quote_reply"]["mention_slot"]]["person"])],
            quote=thread_posts.QuoteInput(
                quoted_record_id=photo_written.record.record_id,
                text=g_cfg["quote_reply"]["quote_excerpt"],
            ),
            additional_kwargs={"timestamp": planned["quote_at"].isoformat()},
            reader_facts=reader_facts,
        )
        # 3. Reaction from a third member on the photo post
        reactor = owner_of(g_cfg["reaction"]["slot"])
        reactions.change(cur, sid, photo_written.record.record_id, reactor.person_id, g_cfg["reaction"]["emoji"], active=True)
        # 4. File post reusing team/the-call-in-eight-moves.pptx
        file_written = thread_posts.write_post(
            cur, sid, file_owner, g_cfg["file_post"]["text"],
            additional_kwargs={
                "timestamp": planned["file_at"].isoformat(),
                ATTACHMENT_LINEAGE_KEY: [pptx_att],
                ATTACHED_FILES_KEY: [pptx_att],
            },
        )
        # 5. Question mentioning @assistant + assistant answer
        parent, founder_addr = thread_posts._lock_active_group(cur, sid)
        q_msg = HumanMessage(
            content=g_cfg["assistant_question"]["text"],
            additional_kwargs={TURN_ID_KEY: q_turn, "timestamp": planned["question_at"].isoformat()},
        )
        _, q_rec = thread_records.append_entry(cur, parent, founder_addr, thread_records.encode(q_msg), actor=asker, kind="question")
        thread_posts.record_question_metadata(
            cur, sid, q_rec.record_id, asker,
            mentions=[thread_posts.MentionTarget.assistant()],
        )
        a_msg = AIMessage(
            content=planned["answer_text"],
            additional_kwargs={TURN_ID_KEY: q_turn, "timestamp": planned["answer_at"].isoformat(), ATTACHMENT_LINEAGE_KEY: []},
        )
        _, a_rec = thread_records.append_entry(cur, parent, founder_addr, thread_records.encode(a_msg), actor=asker, kind="answer")
        # Settled task card row pointing at the real board card.
        cur.execute(
            """INSERT INTO chat.group_card(
                   id, thread_id, record_id, turn_id, place, tool, asker_id, asker_manager,
                   group_rank, raised_at, expires_at, card_enc, state, settled_at, outcome,
                   answered_by, answered_manager, answer_enc, receipt_at, done, result_enc
               ) VALUES (%s, %s, %s, %s, 1, 'create_task', %s, %s, %s, %s, %s, %s, 'answered', %s, 'applies',
                         %s, %s, %s, %s, true, %s)""",
            (
                card_uuid, sid, a_rec.record_id, q_turn,
                asker.person_id, asker.manager_id, group["grant_rank"],
                planned["answer_at"], planned["answer_at"] + dt.timedelta(hours=48), card_sealed,
                planned["answer_at"] + dt.timedelta(seconds=20),
                answered_by.person_id, answered_by.manager_id, answer_sealed,
                planned["answer_at"] + dt.timedelta(seconds=21), result_sealed,
            ),
        )
        # Backdate the five newly appended entries (publications follow the initial 3 posts).
        stamps = [
            (photo_written.record.publication, planned["photo_at"]),
            (quote_written.record.publication, planned["quote_at"]),
            (file_written.record.publication, planned["file_at"]),
            (q_rec.publication, planned["question_at"]),
            (a_rec.publication, planned["answer_at"]),
        ]
        cur.executemany(
            "UPDATE chat.entry SET created_at = %s WHERE thread_id = %s AND publication = %s",
            [(ts, sid, pub) for pub, ts in stamps],
        )
        cur.execute(
            "UPDATE chat.thread_member SET replied_at = %s, read_at = %s WHERE thread_id = %s AND left_at IS NULL",
            (planned["answer_at"], planned["answer_at"] + GAP, sid),
        )
    members = (founder, *(owner_of(s) for s in group["members"]))
    for member in members:
        handle = _Transcript(thread_db.connection, sid, member)
        handle.mark_read(sid, handle.snapshot(sid).reply_revision, through=a_rec.publication)
    return 7  # 5 messages + 1 reaction + 1 group card


def _write_home_thread(c: dict, planned: dict, own: dict) -> int:
    """Create slot 4's Home assistant chat with the finished longer job and the unread check-in."""
    from uuid import UUID

    from langchain_core.messages import AIMessage, HumanMessage
    from traciora.core import thread_db
    from traciora.core.agents import job_records, pass_checks, pass_details, thread_records
    from traciora.core.agents.agent_memory import ATTACHMENT_LINEAGE_KEY
    from traciora.core.agents.skill_registry import tool_label
    from traciora.core.auth.thread_address import Owner, add_member, create_parent, transaction
    from traciora.core.common.i18n import t
    from traciora.core.common.turn_id import TURN_ID_KEY
    from traciora.core.security import envelope
    from traciora.core.tools.workspace.scheduled_tasks import occurrences

    lj = planned["long_job"]
    hc = planned["home_checkin"]
    who = c["who"]
    owner = Owner(who[hc["owner_slot"]]["person"], who[hc["owner_slot"]]["account"])
    sid = own["home_thread_id"]
    ms = lambda dt_obj: int(dt_obj.timestamp() * 1000)  # noqa: E731

    # Build the finished side-job record matching `docs/architecture/side-job-events.md` / `job_tree.py`.
    jobs_list = []
    all_sources: set[str] = set()
    for job in lj["jobs"]:
        j_start = lj["started_at"] + dt.timedelta(seconds=job["started_offset_s"])
        j_end = j_start + dt.timedelta(milliseconds=job["took_ms"])
        all_sources.update(job["sources"])
        rec = {
            "id": job["id"],
            "depth": job["depth"],
            "name": job["name"],
            "status": "done",
            "outcome": job["outcome"],
            "started_at": ms(j_start),
            "ended_at": ms(j_end),
            "took_ms": job["took_ms"],
            "text_offset": 0,
            "tool_events": [
                {
                    "id": ev["id"],
                    "call_id": f"{job['id']}:{ev['id']}",
                    "name": ev["name"],
                    "display_name": tool_label(ev["name"]),
                    "done_name": t(f"tools_done.{ev['name']}"),
                    "status": "succeeded",
                    "started_at": ms(lj["started_at"] + dt.timedelta(seconds=ev["offset_s"])),
                    "ended_at": ms(lj["started_at"] + dt.timedelta(seconds=ev["offset_s"] + ev["took_s"])),
                    "text_offset": 0,
                }
                for ev in job["tool_events"]
            ],
            "sources": job_records.shown_sources(job["sources"]),
            "source_count": len(job["sources"]),
            "files": [],
        }
        if job.get("parent_id"):
            rec["parent_id"] = job["parent_id"]
        if job.get("todos"):
            rec["todos"] = job_records.plan(job["todos"])
        jobs_list.append(rec)

    activity = {
        "tool_events": [
            {
                "id": "h0",
                "name": "execute_sql",
                "display_name": tool_label("execute_sql"),
                "done_name": t("tools_done.execute_sql"),
                "status": "succeeded",
                "started_at": ms(lj["started_at"] + dt.timedelta(seconds=2)),
                "ended_at": ms(lj["started_at"] + dt.timedelta(seconds=10)),
                "text_offset": 0,
            }
        ],
        "jobs": jobs_list,
        "jobs_total": {
            "title": lj["together"],
            "jobs": len(jobs_list),
            "sources": len(all_sources),
            "took_ms": lj["took_ms"],
        },
    }

    job_turn = own["job_turn_id"]
    checkin_turn = own["checkin_turn_id"]
    pass_uuid = UUID(own["pass_id"])
    subj = hc["subject"]
    observed_items, current_subjects = pass_checks.observed([(subj["kind"], subj["id"], f"{subj['code']}:1")], [0, {}])
    told_subject = {"kind": observed_items[0][0], "id": observed_items[0][1], "state": observed_items[0][2]}
    pass_sources = [{"kind": told_subject["kind"], "id": told_subject["id"]}]

    with transaction(thread_db.connection) as cur:
        cur.execute(
            "INSERT INTO chat.address(id, person_id, manager_id, disposition) VALUES (%s, %s, %s, 'staff')",
            (sid, owner.person_id, owner.manager_id),
        )
        create_parent(cur, sid, owner)
        cur.execute("UPDATE chat.thread SET home_person = creator, created_at = %s WHERE id = %s", (lj["started_at"], sid))
        add_member(cur, sid, owner)
        cur.execute(
            """INSERT INTO chat.home(person_id, manager_id, thread_id, first_told_at, reminder_origin, current_subjects_enc)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (person_id) DO UPDATE SET
                   manager_id = EXCLUDED.manager_id, thread_id = EXCLUDED.thread_id,
                   first_told_at = EXCLUDED.first_told_at, reminder_origin = EXCLUDED.reminder_origin,
                   current_subjects_enc = EXCLUDED.current_subjects_enc""",
            (
                owner.person_id, owner.manager_id, sid, hc["at"], hc["at"],
                envelope.encrypt(json.dumps(current_subjects), owner.binding(sid, "current-subjects")),
            ),
        )
        cur.execute("SELECT * FROM chat.thread WHERE id = %s FOR UPDATE", (sid,))
        parent = cur.fetchone()

        # 1. Finished longer job: request + answer with activity.jobs & activity.jobs_total.
        q_msg = HumanMessage(
            content=lj["request"],
            additional_kwargs={TURN_ID_KEY: job_turn, "timestamp": lj["started_at"].isoformat()},
        )
        _, q_rec = thread_records.append_entry(cur, parent, owner, thread_records.encode(q_msg), actor=owner, kind="question")
        a_msg = AIMessage(
            content=lj["answer"],
            additional_kwargs={
                TURN_ID_KEY: job_turn,
                "timestamp": lj["ended_at"].isoformat(),
                "activity": activity,
                ATTACHMENT_LINEAGE_KEY: [],
            },
            response_metadata={"model_name": "seed-v1"},
        )
        _, a_rec = thread_records.append_entry(cur, parent, owner, thread_records.encode(a_msg), actor=owner, kind="answer")

        # 2. Unread Home check-in (settled job_slot + unprompted answer + pass_record + pass_subject).
        task_id = f"home:{sid}"
        input_token = envelope.token(owner.binding(sid, "job-input", task_id), checkin_turn)
        cur.execute(
            """INSERT INTO chat.job_slot(
                   task_id, due_at, thread_id, person_id, manager_id, turn_id,
                   instruction_enc, input_token, state, deadline, finished_at, pass_kind
               ) VALUES (%s, %s, %s, %s, %s, %s, NULL, %s, 'answered', %s, %s, 'pass')""",
            (
                task_id, hc["at"], sid, owner.person_id, owner.manager_id, checkin_turn,
                input_token, hc["at"] + occurrences.RUN_LIMIT, hc["at"],
            ),
        )
        hc_msg = AIMessage(
            content=hc["text"],
            additional_kwargs={
                TURN_ID_KEY: checkin_turn,
                "timestamp": hc["at"].isoformat(),
                "pass_sources": pass_sources,
                "pass_id": str(pass_uuid),
                ATTACHMENT_LINEAGE_KEY: [],
            },
            response_metadata={"model_name": "seed-v1"},
        )
        _, hc_rec = thread_records.append_entry(
            cur, parent, owner, thread_records.encode(hc_msg),
            actor=owner, kind="answer", unprompted=True,
        )
        told_subjects_enc = envelope.encrypt(
            json.dumps([told_subject]),
            owner.binding(sid, "subjects", checkin_turn),
        )
        details_enc = pass_details.seal(
            owner, sid, pass_uuid,
            {"steps": [{"tool": item["name"], "outcome": item["outcome"]} for item in hc["tools"]],
             "checked": observed_items, "items_raised": []},
            [told_subject],
        )
        cur.execute(
            """INSERT INTO chat.pass_record(
                   pass_id, thread_id, turn_id, person_id, manager_id, slot_at, kind, outcome,
                   model_id, model_calls, tool_calls, tokens_in, tokens_out, cost_usd,
                   told_subjects, told_record_id, details_enc, created_at
               ) VALUES (%s, %s, %s, %s, %s, %s, 'pass', 'told', 'seed-v1', 1, %s, 0, 0, 0, %s, %s, %s, %s)
               RETURNING *""",
            (
                pass_uuid, sid, checkin_turn, owner.person_id, owner.manager_id, hc["at"],
                len(hc["tools"]), told_subjects_enc, hc_rec.record_id, details_enc, hc["at"],
            ),
        )
        pass_row = cur.fetchone()
        pass_details.remember(cur, pass_row, [told_subject])
        cur.execute("UPDATE chat.thread SET pass_told_at = %s WHERE id = %s", (hc["at"], sid))
        cur.executemany(
            "UPDATE chat.entry SET created_at = %s WHERE thread_id = %s AND publication = %s",
            [
                (lj["started_at"], sid, q_rec.publication),
                (lj["ended_at"], sid, a_rec.publication),
                (hc["at"], sid, hc_rec.publication),
            ],
        )
        # Mark the finished job read, leave the new check-in unread so Home shows it!
        cur.execute(
            """UPDATE chat.thread_member SET joined_at = %s, read_at = %s, read_publication = %s,
                   replied_at = %s, reply_revision = %s
               WHERE thread_id = %s AND left_at IS NULL""",
            (lj["started_at"], lj["ended_at"] + GAP, a_rec.publication, hc["at"], 2, sid),
        )
    return 6  # address/thread/home + 3 messages + job_slot + pass_record (counted as 6 logical items)


def write(cfg: str, client_id: str, c: dict, group: dict) -> int:
    """Write the full chat story for `cfg` into core DB, threads DB, and attachments store."""
    from seeder import assistant
    from traciora.core.common.i18n import locale_scope
    from traciora.core.core_db.engine import connect, tenant_dsn

    own = own_ids(cfg)
    with locale_scope(cfg):
        with assistant.mapping(cfg, client_id) as (_mconn, live_c):
            planned = plan(cfg, live_c, group)
        with connect(tenant_dsn(client_id)) as conn:
            board_card_state = _create_board_card(
                conn, cfg, own["card_id"], planned["data"]["group"]["board_card"],
                planned["due_local"], planned["due_tz"], planned["answer_at"], c["who"], group["thread_id"],
            )
            conn.commit()
        rows = 1
        rows += _write_group_continuation(c, group, planned, own, board_card_state)
        rows += _write_home_thread(c, planned, own)
    return rows


def reset(client_id: str) -> None:
    """Remove both configurations' chat-story rows and attachment files (blobs + index rows)."""
    from traciora.core import thread_db
    from traciora.core.attachments.blobs import BlobStore
    from traciora.core.attachments.index import AttachmentIndex
    from traciora.core.auth.thread_address import transaction
    from traciora.core.core_db.engine import connect, tenant_dsn

    both = [own_ids(cfg) for cfg in ("en", "ru")]
    cards = [m["card_id"] for m in both]
    group_cards_ids = [m["group_card_id"] for m in both]
    home_tids = [m["home_thread_id"] for m in both]
    att_ids = [aid for m in both for aid in m["attachments"]]

    # 1. Remove attachment blobs and SQLite index rows (no tombstone left behind).
    from traciora.core.attachments.index import default_db_path

    db_path = default_db_path()
    blobs = BlobStore()
    for aid in att_ids:
        with contextlib.suppress(OSError):
            blobs.delete(aid, trigger="user_delete")
        with contextlib.suppress(OSError):
            blobs.retry_deletions()
    if db_path.exists():
        marks = ",".join("?" * len(att_ids))
        with contextlib.closing(sqlite3.connect(db_path)) as db:
            for table in ("attachment_derivatives", "attachment_cleanup_jobs", "attachments"):
                db.execute(f"DELETE FROM {table} WHERE attachment_id IN ({marks})", att_ids)
            db.commit()

    # 2. Remove private thread rows (Home thread + group continuation tables).
    if thread_db.configured_dsn():
        with transaction(thread_db.connection) as cur:
            cur.execute("SET CONSTRAINTS ALL DEFERRED")
            cur.execute("DELETE FROM chat.group_card WHERE id = ANY(%s::uuid[])", (group_cards_ids,))
            cur.execute("DELETE FROM chat.pass_subject WHERE thread_id = ANY(%s)", (home_tids,))
            cur.execute("DELETE FROM chat.home_push WHERE turn_id IN (SELECT turn_id FROM chat.pass_record WHERE thread_id = ANY(%s))", (home_tids,))
            cur.execute("DELETE FROM chat.pass_record WHERE thread_id = ANY(%s)", (home_tids,))
            cur.execute("DELETE FROM chat.home WHERE thread_id = ANY(%s)", (home_tids,))
            cur.execute("UPDATE chat.thread SET last_visible = NULL WHERE id = ANY(%s)", (home_tids,))
            for table, col in (
                ("chat.entry", "thread_id"),
                ("chat.retired_turn", "thread_id"),
                ("chat.reply", "thread_id"),
                ("chat.run", "thread_id"),
                ("chat.thread_state", "thread_id"),
                ("chat.job_slot", "thread_id"),
                ("chat.thread_member", "thread_id"),
                ("chat.feed_event", "thread_id"),
                ("chat.thread", "id"),
                ("chat.address", "id"),
            ):
                cur.execute(f"DELETE FROM {table} WHERE {col} = ANY(%s)", (home_tids,))

    # 3. Remove the seeded board card (append-only `platform.activity` stays, as in `workday.reset`).
    with connect(tenant_dsn(client_id)) as conn:
        for stmt in (
            "DELETE FROM platform.notification_queue WHERE context_public ->> 'task_id' = ANY(%s::text[]) OR context_public ->> 'subject' = ANY(%s::text[])",
            "DELETE FROM platform.notification_alert WHERE payload ->> 'subject' = ANY(%s::text[])",
            "DELETE FROM work.work_item_source WHERE work_item_id = ANY(%s::uuid[])",
            "DELETE FROM work.work_participant WHERE work_item_id = ANY(%s::uuid[])",
            "DELETE FROM work.work_item WHERE id = ANY(%s::uuid[])",
        ):
            params = (cards, cards) if stmt.count("%s") == 2 else (cards,)
            conn.execute(stmt, params)
        conn.commit()
