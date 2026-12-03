"""The knowledge base's unanswered questions (`platform.knowledge_gap`), from `assistant/<cfg>/gaps.json`: the part of the
step `assistant` in the core database that its assistants noted before T, and what people then did with them. Every ask
and every act goes through the product's commands (`commands.knowledge_gaps`: `note` and `tell`, `give_through_task`,
`found`, `dismiss`, `join`), in order of time, each at its own instant (`tenant_binding.at`) and none after T. An ask is
written as the assistant that noted it (the customers' or the staff's), never as who asked; an act as its person.

Two columns no command takes are set after it (rule R1): `created_at` of a question and of its board task, and
`decided_at` of a closed question, which the commands stamp `now()`.

A question's history is append-only (`platform.knowledge_gap_event`), so no build can remove a question once it is
written: `clear` takes away only the lines that told people of it, and `write` leaves a question whose topic is there
as it stands, writes those that are not, and gives the lines back. A configuration without the file has no questions."""
import datetime as dt
import os
from urllib.parse import urlsplit

from seeder import clock, inputs, manifest
from seeder.core import workday
from v1.kb.kb_paths import russian_paths

CUSTOMER = "customer"


def files(cfg):
    """The questions of one configuration, as the file holds them; none where it has no file."""
    name = f"assistant/{cfg}/gaps.json"
    return inputs.load(name)["gaps"] if (inputs.SEED / name).is_file() else []


def plan(cfg, a):
    """(what happens, oldest first; what falls after T and is left out): each with its instant, its question's key and
    either the side and slot that asked or the act. Touches no database."""
    c, events, skipped = workday.Clock(cfg, a), [], []
    for g in files(cfg):
        asks = [(c.at(anchor, None if by == CUSTOMER else c.site_of(by)), {"do": "ask", "by": by}) for anchor, by in g["asks"]]
        acts = [(c.at(x["at"], c.site_of(x["by"])), x) for x in g["then"]]
        for when, what in asks + acts:
            if when > c.t:
                skipped.append(f"question {g['key']}: after T, {what['do']} at {when:%Y-%m-%d %H:%M}")
            else:
                events.append({**what, "at": when, "gap": g["key"], "due": c.day(what["due"]) if what.get("due") else None})
    return sorted(events, key=lambda e: e["at"]), skipped


def page(cfg, path):
    """A page's path in the knowledge engine: the installed Russian name, the source's own in English."""
    return russian_paths()[path] if cfg == "ru" else path


def found_rows(conn, cfg):
    """{key: id} of the configuration's questions the core database holds, by their topics' tokens."""
    from traciora.core.commands.knowledge_gaps import topic_token

    keys = {topic_token(g["topic"]): g["key"] for g in files(cfg)}
    return {keys[bytes(token)]: str(gap) for gap, token in conn.execute(
        "select id, topic_token from platform.knowledge_gap where topic_token = any(%s) order by created_at", (list(keys),)).fetchall()}


def origin():
    """Where a board task's link to its question starts: `PUBLIC_BASE_URL`'s scheme and host as the product's route reads
    it, else nothing, and the link is the place's own path. Not the tenant's configured address, where a demo is not served."""
    public = urlsplit((os.environ.get("PUBLIC_BASE_URL") or "").strip())
    return f"{public.scheme}://{public.netloc}" if public.scheme in ("http", "https") and public.netloc else ""


def act(st, e, gap, held):
    """One act of a person on the open question `gap`; `held` is every question's id by key. The product's refusal raises."""
    from traciora.core.commands import knowledge_gaps
    from traciora.core.queries.scope import Scope

    conn, me, person, at = st.conn, st.actor(e["by"]), st.person(e["by"]), e["at"]
    if e["do"] == "give":
        login = conn.execute("select id::text from identity.login where person_id = %s", (person,)).fetchone()[0]
        scope = Scope(actor_id=me, purpose="display", actor_kind="person", login_id=login, date_to=at.date())
        done = knowledge_gaps.give_through_task(
            conn, scope, me, gap, person=person, to=st.person(e["to"]), expected=None, at=at,
            due_local=dt.datetime.combine(e["due"], dt.time(23, 59)), due_tz=inputs.value("geo.home_zone", st.cfg), origin=origin())
        refused = done if isinstance(done, str) else None
        if not refused:
            workday.backdate(conn, "work.work_item", done.task, at)
    elif e["do"] == "found":
        refused = not knowledge_gaps.found(conn, me, gap, path=page(st.cfg, e["path"]), person=person, at=at)
    elif e["do"] == "dismiss":
        refused = not knowledge_gaps.dismiss(conn, me, gap, person=person, at=at)
    else:
        refused = knowledge_gaps.join(conn, me, gap, into=held[e["into"]], person=person, at=at)
    if refused:
        raise SystemExit(f"assistant: question {e['gap']}: the product refuses {e['do']} at {at:%Y-%m-%d %H:%M} ({refused})")
    if e["do"] != "give":
        conn.execute("update platform.knowledge_gap set decided_at = %s where id = %s", (at, gap))


def write(conn, cfg, a):
    """The configuration's questions with their history, in the caller's transaction; how many the database holds now."""
    from traciora.core.commands import knowledge_gaps
    from traciora.core.content.knowledge import AGENT_ACTOR, PUBLIC_AGENT_ACTOR
    from traciora.core.security import tenant_binding
    from traciora.core.security.actors import actor

    gaps = {g["key"]: g for g in files(cfg)}
    if not gaps:
        return 0
    wrong = [f"{key}: {why}" for key, g in gaps.items() if (why := knowledge_gaps.reject(g["topic"], g["question"]))]
    if wrong:
        raise SystemExit("assistant: the product refuses a question's words: " + ", ".join(wrong))
    st, (events, skipped) = workday.Store(conn, cfg), plan(cfg, a)
    held = found_rows(conn, cfg)
    kept, untold = set(held), held.keys() - told(conn, held)
    for e in events:
        g, at = gaps[e["gap"]], e["at"]
        with tenant_binding.at(at):
            if e["do"] != "ask":
                if e["gap"] not in kept:
                    act(st, e, held[e["gap"]], held)
                continue
            side = CUSTOMER if e["by"] == CUSTOMER else "staff"
            writer = actor(conn, "agent", PUBLIC_AGENT_ACTOR if side == CUSTOMER else AGENT_ACTOR)
            words = {"topic": g["topic"], "question": g["question"], "asked_by": side}
            if e["gap"] in kept:
                noted = knowledge_gaps.Gap(held[e["gap"]], "open", 1, created=e["gap"] in untold)  # its first ask tells again
                untold.discard(e["gap"])
            else:
                noted = knowledge_gaps.note(conn, writer, at=at, **words)
                if noted.created:
                    workday.backdate(conn, "platform.knowledge_gap", noted.id, at)
                    held[e["gap"]] = noted.id
            knowledge_gaps.tell(conn, writer, noted, at=at, asker=None if side == CUSTOMER else st.person(e["by"]), **words)
    if kept:
        skipped.append(f"{len(kept)} questions of an earlier build stay as they are: their history is append-only")
    for item in skipped:
        print(f"SEED assistant {cfg} left out: {item}")
    return len(held)


def add(cfg, client_id):
    """The questions alone on an install that is built, as its build's T gives them; how many it holds now."""
    from traciora.core.core_db.engine import connect, tenant_dsn

    built = manifest.read(manifest.shop_dsn(client_id))
    if built.get("cfg") != cfg:
        raise SystemExit(f"the shop database is built for {built.get('cfg')}, not {cfg}")
    with connect(tenant_dsn(client_id)) as conn:
        rows = write(conn, cfg, clock.anchors(cfg, dt.datetime.strptime(built["asked"], manifest.FORMAT)))
        conn.commit()
    return rows


def told(conn, held):
    """The keys of the questions somebody has a line about."""
    lines = {str(r[0]) for r in conn.execute(
        "select distinct context_public ->> 'gap' from platform.notification_queue where context_public ->> 'gap' = any(%s)",
        (list(held.values()),)).fetchall()}
    return {key for key, gap in held.items() if gap in lines}


def clear(conn, cfg):
    """The lines that told people of the configuration's questions, and their pop-ups. The questions stay (module text)."""
    from traciora.core.commands.knowledge_gaps import line_key

    held = list(found_rows(conn, cfg).values())
    conn.execute("delete from platform.notification_queue where context_public ->> 'gap' = any(%s)", (held,))
    conn.execute("delete from platform.notification_alert where source_key = any(%s)", ([line_key(gap) for gap in held],))
