"""The Russian demo's background calls: the five weeks of ordinary calls up to T, beside the story calls. `plan` places them
(how many a shop's day brings, who answers, which are missed, who is called back and when) by the ledger's `calls.*` rows and
has `call_bank.Bank` say each answered one; the step `calls` loads them. Shares are dealt by a running remainder, not rolled
(ledger size.rate_rule), and everything comes from one seeded `random.Random`, so a T gives the same calls on every build.

The last seven days hold exactly the waiting callers of ledger `calls.queue_at_t`; every other miss in them is returned or
got through before T. Between the desk fix and T-7 days main has the two callers of `calls.callback.main.after` nobody rang
back. Nothing starts, ends or settles after T.

Not planted: the seven named misses of `calls.busiest_mornings_since_fix`, the two auto-fails the judge reads
(`wrong_promise`, `dropped_customer`: the bank has no wording for them), and calls before the five weeks."""
import datetime as dt
import heapq
import math
import random
from zoneinfo import ZoneInfo

from seeder import clock, ids, inputs
from seeder.core.call_bank import WD, Bank

DAYS = 35
LISTED = dt.timedelta(days=7)  # the product's call-back list (call_log_store.SHOWN_FOR), read from that day's midnight on
SETTLED = dt.timedelta(minutes=3)  # a call that ended this long before the read at T is closed (call_log.SETTLE_AFTER is two)
SHARE = {"main": {"5": 26, "6": 26, "7": 22, "29": 26}, "east": {"16": 52, "17": 48}, "west": {"22": 15, "23": 45, "24": 40}}  # of answered calls
RING = {"5": (5, 8), "6": (3, 9), "7": (9, 16), "29": (4, 10), "16": (3, 5), "17": (7, 13), "22": (13, 19), "23": (18, 27), "24": (3, 5)}
KINDS = (("new_enquiry", 62), ("existing_job", 28), ("supplier", 5), ("wrong_number", 2), ("other", 3))  # ledger calls.types
PLACED = (("approval", 35), ("ready", 30), ("supplier", 17), ("confirm", 8))  # ledger calls.outbound mix without the call backs, which are planned
PLACED_AS = {"approval": ("OB04", "OB05", "OB06"), "ready": ("OB01", "OB02", "OB03"), "supplier": ("OB08", "OB09"), "confirm": ("OB10",)}
TAKEN_BACK = ("EJ22", "EJ05", "EJ08")  # what a caller says who was promised a call and got none
OTHERS = ("OT01", "OT02", "OT05", "OT06")  # the colleagues' own calls need their own phones: left out


class Call:
    """One planned call: `legs` are added by the step; `script` is None for a miss and for a call with no recording."""

    def __init__(self, key, site, start, number, direction, desk, slot=None, ring=0, talk=0, script=None, first=None, repeat=False):
        self.key, self.site, self.start, self.number, self.direction = key, site, start, number, direction
        self.desk, self.slot, self.ring, self.talk, self.script, self.first, self.repeat = desk, slot, ring, talk, script, first, repeat

    @property
    def end(self):
        return self.start + dt.timedelta(seconds=self.ring + self.talk)


class Plan:
    def __init__(self, a, T, shops, taken, busy):
        """`a` the clock's anchors, `T` aware, `shops` the places file, `taken` every number a story, a customer or an account
        has, `busy` the story calls' (slot, start, end)."""
        self.a, self.T, self.shops, self.taken = a, T, shops, set(taken)
        self.listed = dt.datetime.combine((T - LISTED).date(), dt.time(), T.tzinfo) - dt.timedelta(hours=1)
        self.rnd = random.Random(ids.name("calls", "background", "ru"))
        self.bank = Bank(self.rnd, a["works"], lambda d: clock.closed("ru", d))
        self.zone = {k: ZoneInfo(p["tz"]) for k, p in shops.items()}
        self.line = {k: next(e for e in p["extensions"] if e.get("rings")) for k, p in shops.items()}
        self.desk = {e["slot"]: e["ext"] for p in shops.values() for e in p["extensions"] if e.get("slot")}
        self.busy = {}
        for slot, start, end in busy:
            self.busy.setdefault(slot, []).append((start, end))
        self.rest, self.out, self.todo, self.n, self.vendor = {}, [], [], 0, {}
        self.windows = [(dt.date(d.year, *map(int, w[0].split("-"))), dt.date(d.year, *map(int, w[1].split("-"))))
                        for w in inputs.value("season.tyre.windows", "ru") for d in {self.T.date(), self.T.date() - dt.timedelta(DAYS)}]

    # ---- small parts

    def dealt(self, key, share):
        """True in `share` (0 to 1) of the calls of this key, by the running remainder from a seeded start."""
        self.rest[key] = self.rest.get(key, self.rnd.random()) + share
        if self.rest[key] < 1:
            return False
        self.rest[key] -= 1
        return True

    def of(self, key, weights):
        """The choice furthest behind its share so far."""
        total = sum(w for _, w in weights)
        owed = self.rest.setdefault(key, {})
        for name, w in weights:
            owed[name] = owed.get(name, self.rnd.random() * 0.5) + w / total
        name = max((name for name, _ in weights), key=lambda x: owed[x])
        owed[name] -= 1
        return name

    def number(self):
        while True:
            found = f"7907{self.rnd.randint(200, 989)}{self.rnd.randint(1000, 9989)}"
            if found not in self.taken:
                self.taken.add(found)
                return found

    def tyres(self, day):
        return any(a <= day <= b for a, b in self.windows)

    def at(self, site, day, minute):
        return dt.datetime.combine(day, dt.time(), self.zone[site]) + dt.timedelta(minutes=minute)

    def duty(self, site, t):
        """Who sits at the shop's desks at `t`; slot 22's day ends at 18:00 on the shop's clock (the roster's templates), the others' at closing."""
        local = t.astimezone(self.zone[site])
        return [s for s in SHARE[site] if self.a["works"](int(s), local.date()) and (s != "22" or dt.time(9) <= local.time() < dt.time(17, 45))]

    def open(self, site, t):
        local = t.astimezone(self.zone[site])
        return not clock.closed("ru", local.date()) and dt.time(9) <= local.time() < dt.time(19, 55)

    def placed(self, slot, start, seconds, latest):
        """`start`, moved to where the person's desk is free for `seconds`: forward, or back when that would pass `latest`."""
        took = self.busy.setdefault(slot, [])
        length = dt.timedelta(seconds=seconds)
        for step in (1, -1):
            t = start
            for _ in range(200):
                hit = next((x for x in took if t < x[1] + dt.timedelta(seconds=40) and t + length + dt.timedelta(seconds=40) > x[0]), None)
                if hit is None:
                    break
                t = hit[1] + dt.timedelta(seconds=41 + self.rnd.randrange(50)) if step > 0 else hit[0] - length - dt.timedelta(seconds=41)
            else:
                continue
            if t + length <= latest:
                took.append((t, t + length))
                return t
        return None

    def push(self, t, what, **more):
        self.n += 1
        heapq.heappush(self.todo, (t, self.n, what, more))

    # ---- what a day brings

    def days(self):
        first = self.T.date() - dt.timedelta(DAYS)
        curve = [(int(h[:2]), w) for h, w in inputs.value("calls.hour_curve", "ru")]
        index = inputs.value("calls.weekday_index", "ru")
        for i in range(DAYS + 1):
            day = first + dt.timedelta(i)
            if clock.closed("ru", day):
                continue
            for site in SHARE:
                mean = inputs.value(f"calls.per_day.{site}", "ru")
                calls = mean * index[WD[day.weekday()]]
                placed = inputs.value("calls.outbound_per_order", "ru") * inputs.value(f"volume.orders_per_day.{site}", "ru")
                extra = calls * inputs.value("season.tyre.calls_up_pct", "ru") / 100 if self.tyres(day) else 0
                for tyres, n in ((False, calls), (True, extra)):
                    for _ in range(self.whole((site, "calls", tyres), n)):
                        if not tyres and self.dealt((site, "out of hours"), inputs.value("calls.out_of_hours_share", "ru") / 100):
                            minute = self.rnd.choice((self.rnd.uniform(480, 535), self.rnd.uniform(1205, 1290)))
                            self.push(self.at(site, day, minute), "miss", site=site, closed=True)
                            continue
                        hour = self.of((site, "hour"), curve)
                        self.push(self.at(site, day, hour * 60 + self.rnd.uniform(0.2, 56)), "inbound", site=site, tyres=tyres)
                for _ in range(self.whole((site, "placed"), placed * 0.9)):
                    self.push(self.at(site, day, self.rnd.uniform(9.4, 19.4) * 60), "placed", site=site)  # a tenth are the call backs

    def whole(self, key, n):
        self.rest[key] = self.rest.get(key, self.rnd.random()) + n
        got = int(self.rest[key])
        self.rest[key] -= got
        return got

    def miss_rate(self, site, desk, local):
        season = inputs.value("calls.season_miss_factor", "ru") if self.tyres(local.date()) else 1
        if site != "main":
            return inputs.value(f"calls.desk.{desk}.now.miss", "ru") / 100 * season
        span = "since" if local.date() >= self.a["s3_fix"] else "before"
        block = "morning" if local.time() < dt.time(11, 30) else "rest"
        return inputs.value(f"calls.main.{span}.miss_{block}", "ru") / 100 * inputs.value(f"calls.desk.{desk}.A2.factor", "ru") * season

    # ---- the events

    def inbound(self, t, site, tyres):
        local = t.astimezone(self.zone[site])
        duty = self.duty(site, t)
        first = self.of((site, "first", tuple(duty)), [(s, inputs.value(f"calls.desk.{self.desk[s]}.{'A2' if site == 'main' else 'now'}.first_ring", "ru")) for s in duty])
        if self.dealt((site, "miss", self.desk[first]), self.miss_rate(site, self.desk[first], local)):
            if self.miss(t, site, self.desk[first]):
                return
        slot = self.of((site, "answers"), [(s, SHARE[site][s]) for s in duty])
        kind = "new_enquiry" if tyres else self.of((site, "kind"), KINDS)
        self.answered(t, site, slot, kind, self.number(), tyres=tyres)

    def miss(self, t, site, desk=None, number=None, follow=True):
        """A call nobody answered and what came of it; False when it could not be followed up before T and has to be answered."""
        local = t.astimezone(self.zone[site])
        desk = desk or self.desk[self.rnd.choice(self.duty(site, t))]
        number = number or self.number()
        call = Call(f"bg/{len(self.out) + 1}", site, t, number, "inbound", None, first=desk)
        if t + dt.timedelta(seconds=40) + SETTLED > self.T:
            return True  # after T: it never rang
        if follow:
            since = site == "main" and local.date() >= self.a["s3_fix"]
            row = inputs.value("calls.callback." + ("main.after" if since else "main.before" if site == "main" else site), "ru")
            median, never = row["median_min"], row.get("never_pct", 0)
            if t > self.listed or since or not self.dealt((site, "never", since), never / 100):
                back = self.returned_at(t, site, median)
                if back is None:
                    return False
                if self.dealt((site, "way"), 0.7):
                    self.push(back, "called_back", site=site, number=number)
                else:
                    self.push(back, "got_through", site=site, number=number)
        self.out.append(call)
        return True

    def returned_at(self, t, site, median):
        back = t + dt.timedelta(minutes=median * math.exp(self.rnd.gauss(0, 0.7)) + 2)
        if not self.open(site, back):
            day = back.astimezone(self.zone[site])
            day = day.date() if day.time() < dt.time(9) else day.date() + dt.timedelta(1)
            while clock.closed("ru", day):
                day += dt.timedelta(1)
            back = self.at(site, day, 545 + self.rnd.uniform(0, 75))
        latest = self.T - dt.timedelta(minutes=14)
        if back <= latest:
            return back
        for _ in range(40):
            back = t + (latest - t) * self.rnd.uniform(0.15, 0.95)
            if back - t > dt.timedelta(minutes=4) and self.open(site, back):
                return back
        return None

    def answered(self, t, site, slot, kind, number, *, must=False, skeleton=None, repeat=False, same=None, tyres=False):
        """One call a desk took, said by the bank; `must` places it before T whatever else the desk is doing."""
        latest = self.T - SETTLED
        local = t.astimezone(self.zone[site])
        unclear = None
        if kind in ("new_enquiry", "existing_job") and not skeleton and not tyres and self.dealt("unclear", 0.12):
            unclear = "unresolved" if kind == "new_enquiry" and self.dealt("unresolved", 0.17 / 0.69) else "resolved"
        if kind == "other":
            skeleton = OTHERS
        if tyres:
            skeleton = ("NE14",)
        script = self.bank.call(kind, slot, site, local.date(), local.hour, number, mix=self.mix(slot, local.date()), tyres=self.tyres(local.date()),
                                skeleton=skeleton, unclear=unclear, repeat=repeat, same=same)
        talk = self.talk(script)
        ring = self.rnd.randint(*RING[slot])
        start = self.placed(slot, t, ring + talk, latest)
        if start is None or (start.astimezone(self.zone[site]).date(), start.astimezone(self.zone[site]).hour < 8) != (local.date(), False):
            if must:
                raise SystemExit(f"no free minute for the call at {t} ({site}, slot {slot})")
            return None
        if kind == "supplier":
            number = self.vendor_number(script, site, start)
        call = Call(f"bg/{len(self.out) + 1}", site, start, number, "inbound", self.desk[slot], slot, ring, talk, script, repeat=self.rang_today(number, start))
        self.out.append(call)
        if script.outcome == "callback_promised":
            self.promised(call)
        return call

    def rang_today(self, number, start):
        home = self.T.tzinfo
        return any(c.number == number and c.direction == "inbound" and c.start < start and
                   c.start.astimezone(home).date() == start.astimezone(home).date() for c in self.out)

    def promised(self, call):
        """The call back the advisor promised: made inside a day, or not made, and then a customer with a car here may ring again."""
        if not self.dealt(("not kept", call.slot), inputs.value(f"p{int(call.slot):02d}.callback_not_kept", "ru") / 100):
            t = call.end + dt.timedelta(minutes=self.rnd.uniform(35, 260))
            if not self.open(call.site, t):
                day = call.start.astimezone(self.zone[call.site]).date() + dt.timedelta(1)
                if clock.closed("ru", day):
                    return
                t = self.at(call.site, day, 545 + self.rnd.uniform(0, 60))
            if t < self.T - dt.timedelta(minutes=14):
                self.push(t, "kept", site=call.site, number=call.number, script=call.script, slot=call.slot)
        elif call.script.kind == "existing_job":
            day = call.start.astimezone(self.zone[call.site]).date() + dt.timedelta(1)
            t = self.at(call.site, day, self.rnd.uniform(605, 1080))
            if not clock.closed("ru", day) and t < self.T - dt.timedelta(minutes=20):
                self.push(t, "again", site=call.site, number=call.number, script=call.script)

    def place(self, t, site, slot, number, *, skeleton=None, same=None, answered=True, must=False):
        """One call the shop places; with no skeleton it has no recording, as when the line did not store one."""
        local = t.astimezone(self.zone[site])
        script = None
        if answered and skeleton:
            script = self.bank.call("outbound", slot, site, local.date(), local.hour, number, skeleton=skeleton, same=same)
        talk = 0 if not answered else self.talk(script) if script else self.rnd.randint(22, 75)
        ring = self.rnd.randint(6, 18) if answered else self.rnd.randint(25, 34)
        start = self.placed(slot, t, ring + talk, self.T - SETTLED)
        if start is None or start.astimezone(self.zone[site]).date() != local.date():
            if must:
                raise SystemExit(f"no free minute to place the call at {t} ({site}, slot {slot})")
            return
        number = number or self.vendor_number(script, site, start)
        self.out.append(Call(f"bg/{len(self.out) + 1}", site, start, number, "outbound", self.desk[slot], slot, ring, talk, script))

    def vendor_number(self, script, site, start):
        """The number of the vendor's person who deals with this shop, the same every time; a cold caller's is new, and so is the
        number when that person is on another call with the shop (two legs of one party at once are one call to the product)."""
        if not script.ctx.get("_vendor") or script.skeleton in ("SU04", "SU08"):
            return self.number()
        number = self.vendor.setdefault((script.ctx["_vendor"], site), None) or self.number()
        self.vendor[script.ctx["_vendor"], site] = number
        near = dt.timedelta(minutes=10)
        return self.number() if any(c.number == number and abs(c.start - start) < near for c in self.out[-60:]) else number

    def talk(self, script):
        return max(6, round(sum(len(t.split()) for _, t in script.turns) / 1.75 * self.rnd.uniform(0.92, 1.12)))

    def mix(self, slot, day):
        """How far an advisor's sheet has moved (calls/DESIGN.md, "a trend is a mix of two sheets"), by 30-day periods back from T."""
        path = {"6": (1.0, 0.87), "24": (1.0, 0.74), "7": (0.18, 0.0)}.get(slot)
        return path[min((self.T.date() - day).days // 30, 1)] if path else 0.0

    # ---- the list at T

    def waiting(self):
        """Ledger calls.queue_at_t: the callers nobody has rung back, so many of them from T's own day."""
        T, queue = self.T, inputs.value("calls.queue_at_t", "ru")
        older = {"main": (1, 3), "east": (), "west": (1, 2, 4)}
        attempts = 0
        for site in SHARE:
            today = queue[site]["from_today"]
            opened = max(self.at(site, T.date(), 543), dt.datetime.combine(T.date(), dt.time(0, 5), T.tzinfo))
            last = T - dt.timedelta(minutes=9)
            # T in the first minutes of a shop's day (west opens an hour after main): the caller rang just before it opened
            first = min(max(opened, T - dt.timedelta(hours=6)), T - dt.timedelta(minutes=24))
            for i in range(today):
                t = first + (last - first) * ((i + self.rnd.uniform(0.2, 0.8)) / today)
                self.push(t, "stays", site=site)
            for back in older[site][:queue[site]["waiting"] - today]:
                day = T.date() - dt.timedelta(back)
                while clock.closed("ru", day):
                    day -= dt.timedelta(1)
                t = self.at(site, day, self.rnd.uniform(9.3, 18.5) * 60)
                attempts += 1
                self.push(t, "stays", site=site, tried=attempts % 2 == 0)
        # main, between the fix and T-7 days: the two callers never called back
        lo, hi = self.at("main", self.a["s3_fix"], 560), self.listed - dt.timedelta(hours=2)
        for i in range(inputs.value("calls.callback.main.after", "ru")["never_named"]):
            t = lo + (hi - lo) * ((i + self.rnd.uniform(0.3, 0.7)) / 2)
            while not self.open("main", t):
                t -= dt.timedelta(hours=5)
            self.push(t, "stays", site="main")

    def run(self):
        self.days()
        self.waiting()
        while self.todo:
            t, _, what, x = heapq.heappop(self.todo)
            t = t.replace(microsecond=0)
            if t >= self.T - SETTLED:
                continue
            site = x["site"]
            duty = self.duty(site, t)
            if what == "inbound":
                self.inbound(t, **x)
            elif what == "miss":  # out of hours: every desk rings and nobody is in
                self.miss(t, site)
            elif what == "stays":
                self.miss(t, site, follow=False)
                if x.get("tried"):  # one try, not answered: the caller is still on the list, with an attempt
                    self.push(t + dt.timedelta(minutes=self.rnd.uniform(40, 80)), "tried", site=site, number=self.out[-1].number)
            elif what == "placed":
                kind = self.of((site, "placed kind"), PLACED)
                slot = self.of((site, "places"), [(s, SHARE[site][s]) for s in duty])
                answered = kind == "supplier" or self.dealt((site, "placed answered"), 0.63)  # 70 % of all (ledger calls.outbound_per_order)
                self.place(t, site, slot, None if kind == "supplier" else self.number(), skeleton=PLACED_AS[kind], answered=answered)
            else:
                slot = x.get("slot") if x.get("slot") in duty else self.of((site, "places"), [(s, SHARE[site][s]) for s in duty])
                if not self.open(site, t) and what == "tried":
                    continue
                if what == "called_back":
                    self.place(t, site, slot, x["number"], skeleton=("OB07",), must=True)
                elif what == "got_through":
                    self.answered(t, site, slot, "new_enquiry", x["number"], must=True)
                elif what == "tried":
                    self.place(t, site, slot, x["number"], answered=False)
                elif what == "kept":
                    same = x["script"].skeleton == "EJ04"
                    self.place(t, site, slot, x["number"], skeleton=("OB01",) if same else None,
                               same={"ctx": x["script"].ctx, "voice": x["script"].voice, "job": x["script"].job} if same else None)
                elif what == "again":
                    self.answered(t, site, slot, "existing_job", x["number"], skeleton=TAKEN_BACK, repeat=True,
                                  same={"ctx": x["script"].ctx, "voice": x["script"].voice, "job": x["script"].job})
        return sorted(self.out, key=lambda c: (c.start, c.key))


def plan(a, T, shops, taken, busy=()):
    return Plan(a, T, shops, taken, busy).run()
