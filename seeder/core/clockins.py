"""The command `clockins`: the demo's attendance brought up to now. The workday step clocks in whoever is on shift at T;
this writes what follows, a few minutes at a time, because a punch cannot be written ahead: the product reads punches
without asking whether their instant has come. Every punch is the product's own (`roster.punch`), at its true instant
and never later than now, on the shifts the product's scan for missing clock-ins reads (what staff were told, not called
off since).

A run writes the `in` of every shift that has reached its arrival and the `out` of every shift that has ended, from the
day before T (as far back as that scan looks) to now. A second run writes nothing. It leaves alone the shifts the
stories keep empty and every shift somebody using the demo punched.

Nobody is clocked in after the grace: between the grace's end and the punch the scan could run and tell the planners of
somebody missing. So a late arrival is a few minutes after the start, inside the grace."""
import datetime as dt

from seeder import clock, ids, inputs, manifest
from seeder.core import workday

MINUTE = dt.timedelta(minutes=1)
EVERY = 5 * MINUTE  # how often the command is run
MARGIN = MINUTE  # what a run may start late by
ARRIVE = (-12, 0)  # minutes around the start at which people clock in
ARRIVE_LATE = (2, 3)
LEAVE = (0, 8)  # minutes after the end at which they clock out
LATE_A_WEEK = 2  # draws a week, which may fall on the same person
PRODUCER, OURS = "app", "seed:"  # workday.clock_in's: the product's own producer, the seed's punch ids


def spread(kind, key, cfg, span):
    return ids.number(kind, key, cfg) % (span[1] - span[0] + 1) + span[0]


def late_shifts(shifts, cfg):
    """The shifts whose person comes a few minutes late: two draws a week over the people the ledger calls late, each by
    his share (`pNN.late`), each for his first, second or third shift of that week."""
    people = [p["slot"] for p in inputs.load("cast.json")["people"] if p["status"] == "active" and f"p{p['slot']:0>2}.late" in inputs.ROWS]
    tickets = [slot for slot in people for _ in range(round(inputs.value(f"p{slot:0>2}.late", cfg)))]
    week = lambda s: s["business_day"] - dt.timedelta(s["business_day"].weekday())  # noqa: E731
    late = set()
    for monday in {week(s) for s in shifts}:
        for draw in range(LATE_A_WEEK):
            key = f"{monday}:{draw}"
            who = str(ids.uuid("person", tickets[ids.number("late", key, cfg) % len(tickets)], cfg))
            theirs = sorted((s["start_at"], s["id"]) for s in shifts if s["person_id"] == who and week(s) == monday)
            nth = ids.number("late_day", key, cfg) % 3
            late |= {sid for _, sid in theirs[nth:nth + 1]}
    return late


def due(shifts, punches, now, cfg, kept=frozenset()):
    """The punches to write at `now`: [(shift, "in" | "out", at)], oldest first. `shifts` are dicts of id, person_id,
    business_day, start_at, end_at, late_from and off (called off, or somebody else's by now); `punches` of shift_id,
    person_id, business_day, log_type, at and ours; `kept` the shifts the stories leave without a punch."""
    late, rows = late_shifts(shifts, cfg), []
    for s in shifts:
        if s["off"] or s["id"] in kept:
            continue
        held = [p for p in punches if p["shift_id"] == s["id"]]
        # a visitor's clock-in that matched no shift is still that person's day
        loose = [p for p in punches if p["shift_id"] is None and (p["person_id"], p["business_day"]) == (s["person_id"], s["business_day"])]
        if any(not p["ours"] for p in held + loose):
            continue
        came = max((p["at"] for p in held if p["log_type"] == "in"), default=None)
        if came is None:
            at = s["start_at"] + spread("arrive", s["id"], cfg, ARRIVE_LATE if s["id"] in late else ARRIVE) * MINUTE
            if now < at and now < s["late_from"] - EVERY - MARGIN:
                continue
            came = min(at, now)  # on the last run before the grace ends, whoever is still on the way arrives now
            rows.append((s, "in", came))
        if not any(p["log_type"] == "out" for p in held):
            left = max(s["end_at"] + spread("leave", s["id"], cfg, LEAVE) * MINUTE, came + MINUTE)
            if left <= now:
                rows.append((s, "out", left))
    return sorted(rows, key=lambda r: (r[2], r[0]["id"], r[1]))


def kept_empty(cfg, a):
    """The stories' shifts with no clock-in: slot 20's no-show (S14) and slot 28's at T (roster.json at_t.late_now)."""
    c = workday.Clock(cfg, a)
    noshow = a["s14_no_show"]
    keys = [s["key"] for s in workday.plan_roster(cfg, c)["shifts"] if s["late"] or (s["slot"], s["day"]) == ("20", noshow)]
    return {str(ids.uuid("shift", key, cfg)) for key in keys}


def read_shifts(conn, people, since, now):
    """The published shifts of `people` from the day `since` to each site's today, as staff were told them."""
    from traciora.core.queries.roster import LATE_FROM, TOLERANCES, promised_shifts, published_punch_promise

    sites = conn.execute("select id::text, ((%s at time zone tz) - make_interval(hours => day_cutoff_hour))::date from core.location l"
                         " where exists (select 1 from workforce.roster_publish p where p.location_id = l.id)", (now,)).fetchall()
    told = [row for site, today in sites if today >= since
            for row in promised_shifts(conn, site, [since + dt.timedelta(i) for i in range((today - since).days + 1)])
            if str(row["person_id"]) in people]
    live = {str(r[0]): r[1:] for r in conn.execute(
        f"select s.id, s.status, s.person_id::text, s.start_at, s.end_at, {LATE_FROM} - s.start_at, l.latitude, l.longitude"
        f" from workforce.shift s join core.location l on l.id = s.location_id {TOLERANCES} where s.id = any(%s::uuid[])",
        ([str(row["id"]) for row in told],)).fetchall()}
    shifts = {}
    for row in told:
        sid, person, site = str(row["id"]), str(row["person_id"]), str(row["location_id"])
        status, holder, start, end, grace, latitude, longitude = live[sid]
        promise = None
        if status == "draft" and holder == person:  # an edit that waits for its publish: the hours staff were told count
            promise = published_punch_promise(conn, shift_id=sid, person_id=person, location_id=site, since=row["business_day"])
            start, end = (promise["start_at"], promise["end_at"]) if promise else (None, None)
        if status != "cancelled" and (start, end) != (row["start_at"], row["end_at"]):
            continue  # a day the shift was on before its newest publish
        shifts[sid] = {"id": sid, "person_id": person, "location_id": site, "business_day": row["business_day"], "start_at": row["start_at"],
                       "end_at": row["end_at"], "late_from": row["start_at"] + grace, "off": status == "cancelled" or holder != person,
                       "promise": promise, "coordinates": None if None in (latitude, longitude) else (float(latitude), float(longitude))}
    return list(shifts.values())


def write(conn, cfg, a, now):
    """Every punch due at `now` (an instant with a zone), in the caller's transaction; what was written, as `due` gives it."""
    from traciora.core.commands import roster
    from traciora.core.security import tenant_binding

    conn.execute("select pg_advisory_xact_lock(hashtext('seed:clockins'))")  # two runs at once: the second reads the first's
    people = {str(ids.uuid("person", p["slot"], cfg)) for p in inputs.load("cast.json")["people"]}
    actors = dict(conn.execute("select person_id::text, actor_id::text from identity.login where person_id = any(%s::uuid[])",
                               (list(people),)).fetchall())
    since = a["T"].date() - dt.timedelta(1)
    shifts = read_shifts(conn, people & actors.keys(), since, now)
    punches = [dict(zip(("shift_id", "person_id", "business_day", "log_type", "at", "ours"), r)) for r in conn.execute(
        "select shift_id::text, person_id::text, business_day, log_type, at, producer = %s and starts_with(producer_punch_id, %s)"
        " from workforce.punch where person_id = any(%s::uuid[]) and (shift_id = any(%s::uuid[]) or shift_id is null and business_day >= %s)",
        (PRODUCER, OURS, list(people), [s["id"] for s in shifts], since)).fetchall()]
    rows = due(shifts, punches, now, cfg, kept_empty(cfg, a))
    for s, log_type, at in rows:
        with tenant_binding.at(at):
            roster.punch(conn, actors[s["person_id"]], log_type=log_type, person_id=s["person_id"], location_id=s["location_id"], at=at,
                         producer_punch_id=f"{OURS}{s['id']}:{log_type}", coordinates=s["coordinates"], shift_id=s["id"], promise=s["promise"])
    return rows


def run(cfg, client_id):
    """The command: one line of what was written. `cfg` None takes the build's."""
    from traciora.core.core_db.engine import connect, tenant_dsn

    built = manifest.read(manifest.shop_dsn(client_id))
    if not built:
        raise SystemExit(f"clockins: {client_id} has no demo: its shop database has no seed.manifest")
    if cfg not in (None, built["cfg"]):
        raise SystemExit(f"clockins: the demo is built for {built['cfg']}, not {cfg}")
    a = clock.anchors(built["cfg"], dt.datetime.strptime(built["asked"], manifest.FORMAT))
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    with connect(tenant_dsn(client_id)) as conn:
        rows = write(conn, built["cfg"], a, now)
        conn.commit()
    count = [sum(1 for r in rows if r[1] == kind) for kind in ("in", "out")]
    print(f"CLOCKINS {built['cfg']} {client_id} in={count[0]} out={count[1]} now={now:%Y-%m-%dT%H:%MZ}")
    return 0
