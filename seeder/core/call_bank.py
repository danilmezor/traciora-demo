"""Background calls out of `v1/calls/bank-ru`: a skeleton, a job block, a caller's voice and an advisor's own wordings put
together into one dialogue, with the level each scorecard check earned and the words that earned it. The generator's form of
the sample assembler in `v1/checks/check_bank_ru.py`: same pieces and form rules, on a real day, shop, advisor and number.
Every choice comes from one `random.Random` the caller seeds and from bags that say every wording of a list before one is
said again, so the same calls asked for in the same order give the same words. No text is written here: sums, phones and
house numbers are put in digits, as the story calls' transcripts have them.

Of calls/DESIGN.md's assembler rules 1 to 3, 5, 7, 10 and 12 are held here; 4 (one urgency a call) and 9 (the designed
lengths) are not, the recognition model of its section 4 neither, and a company's caller (8) is its driver, unnamed."""
import datetime as dt
import random
import re

from seeder import inputs

CHECKS = ("greeting", "name_and_number", "need_discovery", "price_with_next_step", "offered_time", "asked_for_booking", "recap", "objection")
SLOTS = ("5", "6", "7", "29", "16", "17", "22", "23", "24")
SLOT_RE = re.compile(r"\{([a-z_0-9]+)(?:\.([a-z_0-9]+))?\}")
MARK_RE = re.compile(r"\{([ac]):([^|{}]*)\|([^{}]*)\}")
GREET_RE = re.compile(r"(?i)^((Алло|Ой|Да)[,!.]? )?(Здравствуйте|Здрасьте|Добрый день|Добрый|Доброго здоровья)(, [^.!?]*)?[.!]\s*")
WD = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
ACCOUNTS_AT = {"main": ("A1", "A3"), "east": ("A2", "A4"), "west": ()}  # the healthy ones: A5 and A6 are stories
NO_ADV_FILLER = {"да", "нет", "ну", "так", "смотрите", "значит", "поняла", "понял", "да-да", "ага", "хорошо", "итак", "ой", "э-э", "секундочку",
                 "скорее", "похоже", "по", "тут", "вероятнее", "предварительно", "тогда", "сейчас", "одну", "подскажу", "конечно"}
NO_FILLER = {"да", "нет", "не", "ну", "ой", "а", "ага", "угу", "хорошо", "ладно", "так", "и", "хм", "ох", "нет-нет", "да-да", "алло"}
# calls/DESIGN.md assembler rule 7, by parc.json make and model: where a clutch job may go, and where an automatic's fluid may not
CLUTCH_MAKES = {"Lada", "УАЗ", "UAZ", "ГАЗ", "GAZ", "Datsun"}
CLUTCH_MODELS = ("Nexia", "Matiz", "Logan", "Sandero", "Duster", "Solaris", "Accent", "Rio", "Polo", "Rapid", "Lacetti", "Aveo", "Cruze",
                 "Focus", "Transit", "Boxer", "Ducato", "Sprinter")
NO_AUTOMATIC_SAID = ("четырнадцатая", "десятка", "семёрка", "Нива", "Буханка", "Газель", "Соболь", "Нексия", "Боксер", "Спринтер")
# The same for jobs a car's layout rules out, by the model as it is said: no front CV joint on a rear-drive car, no struts, links or
# air conditioning on one built without them. Wider than rule 7's two lists, and from the same general market knowledge.
NOT_ON = {"cv_joint": ("семёрка", "Газель", "Соболь", "Спринтер", "Е-класс"), "front_struts": ("семёрка", "Нива", "Буханка", "Патриот", "Газель", "Соболь"),
          "sway_bar_links": ("семёрка", "Буханка"), "air_conditioning": ("семёрка", "Буханка", "Нива", "десятка", "четырнадцатая")}
HOURS_IN_DIGITS = {"десять": "10", "одиннадцать": "11", "двенадцать": "12", "девять": "9", "восемь": "8", "семь": "7", "шесть": "6", "пять": "5",
                   "четыре": "4", "три": "3", "два": "2"}
HOUR_RE = re.compile(r"(?<![а-яё])(" + "|".join(HOURS_IN_DIGITS) + r") (?=(утра|дня|вечера)(?![а-яё]))")
ADDRESS = {"main": "Московское шоссе, 40", "east": "Десятый Инженерный проезд, 30", "west": "улица Техническая, 30"}  # as the story calls' transcripts write them


def bank(name):
    return inputs.load(f"calls/bank-ru/{name}.json")


def thousands(x):
    return f"{x // 1000} {x % 1000:03d}" if x >= 10000 else str(x)


def phone_said(number):
    d = number[-10:]
    return f"{d[:3]} {d[3:6]} {d[6:8]} {d[8:]}"


def r10(x):
    return int(round(x / 10.0) * 10)


def words(text):
    return re.sub(r"[^а-яёa-z0-9 ]+", " ", text.lower().replace("ё", "е")).split()


def genders(t, advisor, caller):
    return MARK_RE.sub(lambda m: m[2] if (advisor if m[1] == "a" else caller) == "m" else m[3], t)


def tidy(t):
    t = re.sub(r"\s+", " ", t.strip())
    t = re.sub(r"\s+([,.?!…:;])", r"\1", t)
    t = re.sub(r",\s*,", ",", t)
    t = re.sub(r"^[,—\s]+", "", t)
    t = re.sub(r"([?!…])\.(?!\.)", r"\1", t)
    t = re.sub(r"(?<!\.)\.\.(?!\.)", ".", t)
    t = re.sub(r"([.?!]) ([,.])", r"\1", t)
    if t and t[0].isalpha():
        t = t[0].upper() + t[1:]
    t = re.sub(r"(?<!\.\.)([.?!]\s+)([а-яё])", lambda m: m[1] + m[2].upper(), t)
    if t and t[-1] not in ".?!…—»":
        t += "."
    return HOUR_RE.sub(lambda m: HOURS_IN_DIGITS[m[1]] + " ", t)


def lower_first(t):
    return t if not t or t[0] == "{" or t.startswith("Ермак") else t[0].lower() + t[1:]


def fill(t, ctx):
    def one(m):
        v = ctx.get(m[1])
        if v is None:
            return m[0]
        if isinstance(v, dict):
            return str(v.get(m[2] or "", m[0]))
        return m[0] if m[2] else str(v)
    for _ in range(4):
        n = SLOT_RE.sub(one, t)
        if n == t:
            break
        t = n
    return t


def available(ctx, name, form):
    v = ctx.get(name)
    return v is not None and ((form or "") in v if isinstance(v, dict) else not form)


class Script:
    """One assembled call: `turns` as (role, text), what the scorecard reads in it, and who called."""

    def __init__(self, **found):
        self.__dict__.update(found)


class Bank:
    """`works(slot, day)` and `closed(day)` are the clock's: no time is offered on a day the shop is closed or the advisor is off."""

    def __init__(self, rnd, works, closed):
        self.rnd, self.works, self.closed = rnd, works, closed
        self.forms, blocks = bank("forms"), bank("job-blocks")
        self.jobs, self.generic = blocks["jobs"], blocks["generic_objections"]
        self.adv = {s: bank(f"advisors/{s}") for s in SLOTS}
        self.voices = bank("voices")["voices"]
        self.unclear = bank("unclear")["openings"]
        self.ne = bank("skeletons-new-enquiry")["skeletons"]
        self.ej = bank("skeletons-existing-job")["skeletons"]
        self.oth = bank("skeletons-other")
        catalogue = inputs.load("catalogue.json")
        self.catalogue = {j["key"]: j for j in catalogue["jobs"]}
        self.parts_class = catalogue["configurations"]["ru"]["parts_class_multiplier"]
        self.models = list(zip(inputs.load("parc.json")["configurations"]["ru"]["models"], self.forms["cars"]))
        self.accounts = {a["id"]: a for a in inputs.load("accounts.json")["ru"]["accounts"]}
        self.vendors = inputs.load("vendors.json")["ru"]
        self.bags, self.ranks, self.greeted = {}, {}, {}

    # ---- dealing

    def deal_rank(self, key):
        """The next of twenty evenly spaced ranks, shuffled a round: levels are dealt, not rolled (ledger size.rate_rule)."""
        bag = self.ranks.setdefault(key, [])
        if not bag:
            bag += [(i + 0.5) / 20 for i in range(20)]
            self.rnd.shuffle(bag)
        return bag.pop()

    @staticmethod
    def level(sheet, check, rank):
        a, b, _ = sheet[check]
        return 0 if rank * 100 < a else 1 if rank * 100 < a + b else 2

    def levels(self, slot, mix):
        """One call's level of every check; `mix` is the share of the advisor's later sheet, or of slot 17's for slot 7."""
        a = self.adv[slot]["style_sheet"]
        first, last = (a["first"], a["last"]) if "first" in a else (a, self.adv["17"]["style_sheet"] if slot == "7" else a)
        sheet = last if self.rnd.random() < mix else first
        ranks = {c: self.deal_rank((slot, c)) for c in CHECKS}
        if self.rnd.random() < 0.7:  # calls/DESIGN.md section 2: the same rank in both in 70 % of calls
            ranks["asked_for_booking"] = ranks["offered_time"]
        return {c: self.level(sheet, c, ranks[c]) for c in CHECKS}

    def pick(self, lst, ctx=None, key=None):
        """A wording from the list's bag: none is said again before the others have been; only those whose slots can be filled."""
        if not lst:
            return None
        key = key if key is not None else tuple(lst)
        ok = [x for x in lst if x]
        if ctx is not None:
            ok = [x for x in ok if all(available(ctx, m[1], m[2]) for m in SLOT_RE.finditer(x))] or ok
        if not ok:
            return None
        bag = self.bags.setdefault(key, [])
        cand = [x for x in bag if x in ok]
        if not cand:
            cand = ok[:]
            self.rnd.shuffle(cand)
            bag[:] = [x for x in bag if x not in ok] + cand
        bag.remove(cand[0])
        return cand[0]

    def pick_skeleton(self, pool, key):
        bag = self.bags.setdefault(key, [])
        cand = [x for x in bag if x in pool]
        if not cand:
            cand = pool[:]
            self.rnd.shuffle(cand)
            bag += cand
        bag.remove(cand[0])
        return cand[0]

    # ---- sums, times, cars

    def money(self, x, style):
        if style != "round":
            t = thousands(r10(x)) + (" рублей" if style == "full_rub" else "")
            return {"": t, "acc": t}
        t = f"{int(round(x / 100.0) * 100)}"
        if x >= 2000:  # «двенадцать с половиной», the bank's round style, in the story calls' digits
            whole, half = divmod(int(round(x / 500.0)), 2)
            t = f"{whole} с половиной" if half else f"{whole} {self.thousand(whole)}"
        return {"": t, "acc": t}

    @staticmethod
    def thousand(n):
        return "тысяч" if n % 100 in (11, 12, 13, 14) else {1: "тысяча", 2: "тысячи", 3: "тысячи", 4: "тысячи"}.get(n % 10, "тысяч")

    def price(self, key, cls, company=False):
        if not key:
            return None
        e = self.catalogue[key]["ru"]
        f = (e.get("hours_by_class") or {}).get(cls) or 1.0
        if e["labour_pricing"] == "menu":
            total = (e["labour_price_company"] if company else e["labour_price"])["after_rise"] * f
        else:
            total = e["hours"] * f * (1700 if company else 1900)
        pm = self.parts_class[cls] if e.get("parts_scale_with_class") else 1.0
        for p in e["parts"]:
            opts = {o["tier"]: o for o in p["options"] if not o.get("story")}
            o = opts.get("standard") or list(opts.values())[0]
            lp = o["list_price"] * pm * (0.9 if company else 1.0)
            total += (r10(lp) if lp >= 10 else lp) * p["qty"]
        return r10(total + sum(fee.get("price", 0) for fee in e.get("fees") or []))

    def share(self, job, day):
        """A job's share of the calls on a day: air conditioning and batteries follow the year (ledger season.*_curve)."""
        curve = {"air_conditioning": "season.ac_curve", "battery": "season.battery_curve"}.get(job["key"])
        return job["lead_share"] * (inputs.value(curve, "ru")[day.month - 1] if curve else 1)

    def beside(self, job, ctx, day):
        """A job that can come up on this call's car beside its main one: the body and the layout take it, and air conditioning only in the warm months."""
        return (ctx["cls"] in job["vehicle_classes"] and not ctx["car_model"][""].startswith(NOT_ON.get(job["key"], ("-",)))
                and (job["key"] != "cv_joint" or ctx.get("car_make") != "БМВ") and self.share(job, day) >= job["lead_share"] / 2
                and job["key"] not in ("clutch", "atf_service", "timing_belt"))

    def duration(self, key):
        h = self.catalogue[key]["ru"]["hours"] if key else 1.0
        return next((text for lim, text in self.forms["durations"] if h <= lim), self.forms["durations"][-1][1])

    def time_val(self, offset, hhmm, day):
        key = "today" if offset == 0 else "next" if offset == 1 else WD[(day.weekday() + offset) % 7]
        d, h = self.forms["days"][key], self.forms["hours"][hhmm]
        return {"": d["v"] + " " + h["v"], "v": d["v"] + " " + h["v"], "na": d["na"] + " " + h["na"], "nom": d["nom"] + ", " + h["nom"],
                "k": d["v"] + " " + h["k"], "day": d["v"], "do": d["do"], "_": (offset, hhmm)}

    def open_after(self, day):
        """The first day after `day` the shops are open, as an offset."""
        return next(i for i in range(1, 7) if not self.closed(day + dt.timedelta(i)))

    def two_times(self, slot, day, hour):
        keys = list(self.forms["hours"])
        slots = [k for k in keys if k.endswith(":00")] * 4 + [k for k in keys if k.endswith(":30")]
        near = [i for i in range(6) if not self.closed(day + dt.timedelta(i))]
        offsets = [i for i in near if self.works(int(slot), day + dt.timedelta(i))] or near
        opts = [(off, hh) for off in offsets for hh in (self.rnd.choice(slots) for _ in range(4)) if off or int(hh[:2]) >= hour + 2]
        if not opts:
            opts = [(self.open_after(day), "10:00"), (self.open_after(day), "16:00")]
        a = self.rnd.choice(opts)
        far = [o for o in opts if o[0] != a[0] or abs(int(o[1][:2]) - int(a[1][:2])) >= 3]
        b = self.rnd.choice(far or [(a[0], "10:00" if a[0] and int(a[1][:2]) >= 14 else "17:00" if int(a[1][:2]) < 14 else "19:00")])
        a, b = sorted((a, b))
        return self.time_val(*a, day), self.time_val(*b, day)

    def chosen_of_two(self, ctx):
        t = dict(self.rnd.choice([ctx["time_1"], ctx["time_2"]]))
        if ctx["time_1"]["_"][0] == ctx["time_2"]["_"][0]:
            t["day"] = self.forms["hours"][t["_"][1]]["v"]
        return t

    def draw_car(self, job):
        def fits(m, c):
            if m["vehicle_class"] not in job["vehicle_classes"]:
                return False
            if c["said"]["nom"].startswith(NOT_ON.get(job["key"], ("-",))) or (job["key"] == "cv_joint" and m["make"] == "BMW"):
                return False
            timing = {e["timing"] for e in m["engines"]}
            if job["key"] == "timing_belt":
                return "belt" in timing
            if job["key"] == "clutch":
                return timing != {"none"} and (m["make"] in CLUTCH_MAKES or any(x in m["model"] for x in CLUTCH_MODELS))
            if job["key"] == "atf_service":
                return timing != {"none"} and not c["said"]["nom"].startswith(NO_AUTOMATIC_SAID)
            return True
        pool = [x for x in self.models if fits(*x)]
        m, c = self.rnd.choices(pool, weights=[x[0]["share"] for x in pool])[0]
        return m, c, self.rnd.randint(max(m["year_from"], 2003), min(m["year_to"] or 2025, 2025))

    def units(self, company, key):
        """A company's vehicles the job can be done on: each with its said model."""
        said = ((u, next(m for m in self.forms["fleet_models"] if m["match"] in u["model"])["said"]) for u in company["fleet"])
        return [(u, x) for u, x in said if not x["nom"].startswith(NOT_ON.get(key, ("-",)))]

    # ---- one call's slots

    def context(self, slot, site, day, hour, phone, job, voice, company=None):
        rnd, forms, a, info = self.rnd, self.forms, self.adv[slot], self.forms["sites"][site]
        names = forms["sample_names"]
        kazan = "_kazan" if site == "west" and rnd.random() < 0.6 else ""
        sex = voice.get("caller_sex") or rnd.choice("mf")
        first = rnd.choice(names[("male" if sex == "m" else "female") + kazan])
        last = rnd.choice(names["surname" + kazan]) + ("" if sex == "m" else "а")
        patronymic = rnd.choice(names[("patronymic_male" if sex == "m" else "patronymic_female") + kazan])
        others = [s for k, v in forms["sites"].items() if k != site for s in v["advisors"] if s != "22"]
        manager = info["manager"] if info["manager"] != slot else "4"
        past = forms["days"][WD[(day.weekday() - rnd.choice([2, 3, 4])) % 7]]["past"]
        eta = self.time_val(rnd.choice([i for i in (1, 2, 3) if not self.closed(day + dt.timedelta(i))] or [4]), "10:00", day)["day"]
        both = lambda x: {"": x["nom"], "acc": x["acc"]}  # noqa: E731
        person = lambda s: dict(forms["people"][s], **{"": forms["people"][s]["nom"]})  # noqa: E731
        vendor = rnd.choice([v for v in self.vendors if site in v.get("serves", []) and v["id"] in ("V1", "V2", "V3", "V4", "V5")])
        ctx = dict(
            _style=a["price_style"], _a=a["gender"], _c=sex, _site=site, advisor_first=dict(a["name_forms"], **{"": a["name_forms"]["nom"]}),
            shop_address=ADDRESS[site], shop_short={"": info["shop_short"]["nom"], "na": info["shop_short"]["na"]},
            shop_hours=forms["shop_hours"], closing_time=forms["closing_time"], warranty=forms["warranty"],
            greet=forms["greet"]["morning" if hour < 12 else "day" if hour < 17 else "evening"], tech_name=person(rnd.choice(info["techs"])),
            manager_name=person(manager), other_advisor=person(rnd.choice(others)), customer_first=first, customer_last=last,
            customer_title=f"{first} {patronymic}" if voice.get("about", "").startswith(("Пожилой", "Диспетчер")) else first,
            customer_phone_said=phone_said(phone) if phone else None, name_comma="", comma_name="", car_comma="",
            ready_time=self.later(forms["ready_time"], hour), callback_time=self.later(forms["callback_time"], hour),
            drop_day=rnd.choice(forms["drop_day"]).replace("<weekday.past>", past), part_eta=rnd.choice(forms["part_eta"]).replace("<day.v>", eta),
            part_name=both(rnd.choice(forms["parts"])), lost_item=both(rnd.choice(forms["lost_items"])),
            bill_line=both(rnd.choice(forms["bill_lines"][:3])), asked_for=both(rnd.choice(forms["asked_for"])),
            asked_for_person=both(rnd.choice(forms["asked_for_person"])), competitor_place=rnd.choice(forms["competitor_place"]),
            delivery_window=self.later(forms["delivery_window"], hour), order_ref_said=str(rnd.randint(1100, 9899)),
            vendor_rep=rnd.choice(forms["vendor_rep"]), vendor_name=vendor["name"], _vendor=vendor["id"], objection_probe=None, objection_answer=None,
            time_chosen=None, job_question=None, advisor_heard=None)
        if company:
            u, said = rnd.choice(self.units(company, job["key"]))
            unit = forms["units"][str(int(re.sub(r"\D", "", u["unit"]) or 1))]
            tail = re.sub(r"\D", "", u["plate"])[:3]
            ctx.update(company_name=company["name"].replace("Автошкола", "автошкола"), unit={"": unit["nom"], "acc": unit["acc"]},
                       plate_tail_said={"": tail, "acc": tail}, car_make=None, cls="van")
            year = u["year"]
        else:
            m, c, year = self.draw_car(job)
            ctx.update(car_make=c["make_said"] or None, cls=m["vehicle_class"], _model=(m["make"], m["model"]))
            said = c["said"]
        short, full = (forms["years"][str(year)][k] for k in ("short", "said"))
        ctx.update(car_model=dict(said, **{"": said["nom"]}), car_year_short={"": short["nom"], "gen": short["gen"]},
                   car_year_said={"": full["nom"], "gen": full["gen"]})
        return ctx

    def later(self, said, hour):
        """One of the closed list's times that is still ahead at `hour`."""
        limit = {"утр": 9, "до обеда": 11, "после обеда": 13, "к четырём": 14, "к пяти": 15, "к шести": 16, "в течение часа": 18, "через": 18,
                 "вечер": 17, "конца дня": 17, "закрыти": 18}
        ok = [t for t in said if all(hour <= h for k, h in limit.items() if k in t)]
        return self.rnd.choice(ok or [t for t in said if "час" in t or "закрыти" in t] or said)

    def set_job(self, ctx, job, day, company=False, second=False):
        rnd, cat, style = self.rnd, job["catalogue"], ctx["_style"]
        cls = ctx["cls"] if ctx["cls"] in job["vehicle_classes"] else job["vehicle_classes"][0]
        p, alt, look = (self.price(cat.get(k), cls, company) for k in ("price", "price_alt", "inspection_price"))
        i = rnd.randrange(len(job["job_said"]))
        if second:
            ctx.update(second_job_said=job["job_said"][i], second_job_inf=job["job_inf"][i], second_price=self.money(p, style),
                       second_need=rnd.choice([c["need"] for c in job["customer_says"] if c["kind"] == "accurate"]))
            return
        ctx.update(price=self.money(p, style), price_alt=self.money(alt, style) if alt else None,
                   inspection_price=self.money(look, style) if look else None, job_duration=self.duration(cat["price"]),
                   competitor_price=self.money(int(round(p * 0.7 / 500.0)) * 500 or 500, "short"),
                   job_said={"": job["job_said"][i], "na": job["job_said_na"][i]}, job_inf=job["job_inf"][i], job_do=job["job_do"][i],
                   job_explain=rnd.choice(job["explain"]), inspection_line=job.get("inspection_line"), depends=None, price_statement=None)
        ctx["price_statement"] = self.pick(job["price_statement"], ctx)
        ctx["depends"] = self.pick(job["depends"], ctx)
        dear = lambda j: self.price(j["catalogue"]["price_alt"] or j["catalogue"]["price"], cls, company)  # noqa: E731
        found = rnd.choice([j for j in self.jobs if j.get("found") and j["key"] != job["key"] and self.beside(j, ctx, day) and dear(j) <= 15000])
        k = rnd.randrange(len(found["job_said"]))
        ctx.update(found_job_said=found["job_said"][k], found_job_inf=found["job_inf"][k], found_reason=found["found"],
                   found_price=self.money(dear(found), style), bill_total=self.money(r10(p * 1.05), style),
                   _found_total=self.money(r10((p + dear(found)) * 1.05), style))

    # ---- the call

    def call(self, kind, slot, site, day, hour, phone, *, mix=1.0, tyres=False, skeleton=None, unclear=None, repeat=False, same=None):
        """A call of `kind` (new_enquiry, existing_job, supplier, wrong_number, other, outbound) that `slot` takes or makes at `site`.
        `skeleton` names the ones to draw from; `same` is the context of an earlier call this one follows up. A draw whose words
        break a rule of `faults` is drawn again with the same levels."""
        levels = self.levels(slot, mix) if kind in ("new_enquiry", "existing_job") else None
        for _ in range(60):
            made = Talk(self, slot, site, day, hour, phone).run(kind, levels, tyres, skeleton, unclear, repeat, same)
            if not faults(made):
                return made
        raise SystemExit(f"no clean {kind} call for slot {slot} on {day}: {faults(made)}")


def faults(script):
    """What an assembled call must not have: a slot or marker left open, a speaker saying one line twice, a price that names
    the pump after the caller said it is new, a Latin word."""
    text = "\n".join(t for _, t in script.turns)
    found = []
    if re.search(r"[{}<>|]|None", text):
        found.append("open slot: " + next(t for _, t in script.turns if re.search(r"[{}<>|]|None", t)))
    if re.search(r"[A-Za-z]", text):
        found.append("Latin")
    said = [(who, " ".join(words(t))) for who, t in script.lines]
    long = [x for x in said if len(x[1].split()) >= 3]
    if len(long) != len(set(long)):
        found.append("a line said twice")
    new_pump = next((i for i, (who, t) in enumerate(said) if who == "customer" and "помп" in t and "недавно" in t), None)
    if new_pump is not None and any("помп" in t for who, t in said[new_pump + 1:] if who == "manager"):
        found.append("the pump is new")
    return found


class Talk:
    """One call being assembled: its lines in order, each manager line with the check it was said for."""

    def __init__(self, bank_, slot, site, day, hour, phone):
        self.b, self.rnd, self.slot, self.site, self.day, self.hour, self.phone = bank_, bank_.rnd, slot, site, day, hour, phone
        self.a = bank_.adv[slot]
        self.lines = []  # [role, text]
        self.proof = {}  # check -> [line index, level]
        self.said = {}  # check -> the words said for it
        self.v = self.ctx = None
        self.st = dict(price_asked=False, doubt=False, known=False, ot_na=False, agreed=False, unclear=None, unresolved=False, prev_said=True,
                       name_known=False, car_known=False, callback=False, recap_raw=None, tatar=False, heard=False, tail=False, L={})

    def refresh(self):
        c, st = self.ctx, self.st
        name = c["customer_title"]
        c["advisor_heard"] = self.a["name_forms"]["nom"] if st["heard"] else None
        c["name_comma"] = name + ", " if st["name_known"] else ""
        c["comma_name"] = ", " + name if st["name_known"] else ""
        c["car_comma"] = c["car_model"][""] + ", " if st["car_known"] else ""

    def render(self, t):
        return tidy(genders(fill(t, self.ctx), self.ctx["_a"], self.ctx["_c"]))

    def A(self, t, check=None, level=None):  # noqa: N802  the advisor says t, for a check when one is named
        if t is None or t == "<skip>":
            self.st["prev_said"] = False
            return
        self.refresh()
        st, lines = self.st, self.lines
        if st["tatar"] == "hello" and self.a["moves"].get("tatar"):
            t = self.rnd.choice(self.a["moves"]["tatar"]["hello"]) + " " + t
            st["tatar"] = True
        t = re.sub(r"\{(a_ok|a_yes|a_sorry)\}", lambda m: self.b.pick(self.a["tokens"][m[1]]), t)
        if lines and lines[-1][0] == "manager" and len(lines[-1][1].split()) <= 2 and not any(i == len(lines) - 1 for i, _ in self.proof.values()) \
                and lines[-1][1].split()[0].strip(".,!?…:").lower() == t.split()[0].strip(".,!?…:").lower():
            lines.pop()  # a bare «Да-да.» before a line that opens with the same word
        lines.append(["manager", self.render(t)])
        if check:
            self.proof[check] = (len(lines) - 1, level)
        st["prev_said"] = True

    def AG(self, t, check=None, level=None):  # noqa: N802  a generic line, which may take one of the person's own fillers
        if t and t != "<skip>" and len(t.split()) > 3 and self.rnd.random() < 0.3 and t[0] != "{" and t.split()[0].strip(".,!?…:").lower() not in NO_ADV_FILLER:
            f = self.b.pick(self.a["fillers"])
            before = self.lines[-1][1].lower() if self.lines and self.lines[-1][0] == "manager" else ""
            if f.split()[0].strip(".,!?…:").lower() not in re.findall(r"[а-яё-]+", before):
                t = f + " " + (lower_first(t) if f[-1] == "," else t)
        self.A(t, check, level)

    def C(self, t):  # noqa: N802
        if t is not None:
            self.refresh()
            self.lines.append(["customer", self.render(t)])

    def move(self, name, check=None, level=None):
        self.A(self.b.pick(self.a["moves"][name], self.ctx), check, level)

    def tier(self, beat, idx=None):
        lst = beat["say"].get(self.a["tier"]) or beat["say"].get("exact")
        t = lst[idx % len(lst)] if idx is not None else self.b.pick(lst, self.ctx)
        if t and "{advisor_first" in t:
            self.st["heard"] = True
        return t

    def say_beat(self, beat):
        self.A(self.tier(beat, self.st["pair_idx"]) if beat.get("pair") == "prev" and "pair_idx" in self.st else self.tier(beat))

    def wrap(self, line, first=False, tail=False):
        """The caller's own colour: an opener or a filler, and on the first line, an answer or a doubt at most one tail a call."""
        rnd, v = self.rnd, self.v
        if first and v["opener"] and rnd.random() < 0.6:
            line = self.b.pick(v["opener"]) + " " + line
        elif rnd.random() < v["filler_rate"] and line[0] != "{" and line.split()[0].strip(".,!?…").lower() not in NO_FILLER:
            f = self.b.pick(v["filler"])
            line = f + " " + (lower_first(line) if f[-1] not in ".!?…" else line)
        if (first or tail) and not self.st["tail"] and rnd.random() < v["tail_rate"] and line.rstrip()[-1] != "?":
            line = line.rstrip() + ("" if line.rstrip()[-1] in ".!?…" else ".") + " " + self.b.pick(v["tail"])
            self.st["tail"] = True
        return line

    def when(self, cond):
        if not cond:
            return True
        st = self.st
        expr = re.sub(r"\bL\.([a-z_]+)", r"LV('\1')", cond)
        env = dict(LV=lambda k: st["L"].get(k) if st["L"].get(k) is not None else -1, price_asked=st["price_asked"], doubt=st["doubt"],
                   known=st["known"], ot_na=st["ot_na"], booked=st["L"].get("asked_for_booking") == 2, agreed=st["agreed"],
                   unclear=st["unclear"] is not None, prev_said=st["prev_said"])
        return bool(eval(expr, {"__builtins__": {}}, env))  # the bank's own `when` expressions, files of this repository

    def tatar_open(self, line):
        if self.st["tatar"] == "start":
            self.st["tatar"] = "hello"
            return self.rnd.choice(self.b.forms["west_tatar"]["hello"]) + " " + GREET_RE.sub("", line, count=1)
        return line

    def greeting(self, level):
        """Dealt by its rendered text: no greeting of a person's is repeated while another of theirs is unused."""
        ws, used = self.a["checks"]["greeting"][str(level)], self.b.greeted.setdefault(self.slot, [])
        cand = [w for w in ws if tidy(fill(w, self.ctx)) not in used]
        if not cand:
            gone = {tidy(fill(w, self.ctx)) for w in ws}
            used[:] = [x for x in used if x not in gone]
            cand = list(ws)
        w = self.rnd.choice(cand)
        used.append(tidy(fill(w, self.ctx)))
        self.A(w, "greeting", level)
        self.st["heard"] = level == 2

    def own(self, check, level, prefer=None, heard=False):
        """The advisor's own wording of a check at a level; `heard` leaves out the silent one."""
        ws = list(self.a["checks"][check][str(level)])
        if prefer:
            pr = [w for w in ws if prefer in w]
            if pr and (self.ctx.get(prefer.strip("{}")) is not None or prefer == "{job_question}"):
                ws = pr
        elif check == "price_with_next_step":
            ws = [w for w in ws if "{inspection_line}" not in w] or ws
        if heard:
            ws = [w for w in ws if w != "<skip>"] or ws
        return self.b.pick(ws, self.ctx, key=(self.slot, check, str(level)))

    def unclear_open(self, level, first=True):
        """An unclear opening, what the advisor asks and the second answer; False when it stays unclear."""
        u, b = self.st["unclear"], self.b
        k = self.rnd.randrange(len(u["opening"]))
        self.C(self.tatar_open(self.wrap(u["opening"][k], first)))
        self.A(b.pick(u["ask"][self.a["tier"]]) if u.get("ask") else b.pick(self.a["moves"]["ask_what"], self.ctx))
        self.C(self.wrap(u["second_answer"][k]))
        self.A(u["advisor_second"][str(level)], "need_discovery", level)
        if self.st["unresolved"]:
            return False
        self.C(self.wrap(b.pick(u["third_answer"][str(level)])))
        return True

    def run(self, kind, levels, tyres, skeleton, unclear, repeat, same):
        return self.new_enquiry(levels, tyres, skeleton, unclear) if kind == "new_enquiry" else \
            self.other(kind, levels, skeleton, unclear, repeat, same)

    def made(self, kind, **found):
        """The call as turns: consecutive lines of one speaker are one; each check's proof names its turn."""
        turns, at = [], []
        for who, t in self.lines:
            if turns and turns[-1][0] == who:
                turns[-1] = (who, turns[-1][1] + " " + t)
            else:
                turns.append((who, t))
            at.append(len(turns) - 1)
        proof = {c: {"segment": at[i], "quote": self.lines[i][1], "level": level} for c, (i, level) in self.proof.items()}
        return Script(kind=kind, lines=[tuple(x) for x in self.lines], turns=turns, proof=proof, state=self.st, ctx=self.ctx, slot=self.slot,
                      **found)

    def better(self, check):
        """The advisor's own level-2 wording of a check, filled for this call: what the coaching line says to try."""
        ctx = self.ctx
        ctx["time_chosen"] = ctx.get("time_chosen") or ctx.get("time_1")
        ctx["next_step"] = ctx.get("next_step") or self.b.pick(self.a["moves"]["next_step"])
        self.st["name_known"], self.st["car_known"] = True, True
        self.refresh()
        asked = {"customer_phone_said": ctx["customer_phone_said"], "job_question": ctx["job_question"] not in (None, "?")}
        ok = [w for w in self.a["checks"][check]["2"] if all(available(ctx, m[1], m[2]) and asked.get(m[1], True) for m in SLOT_RE.finditer(w))
              and "inspection_line" not in w]
        for w in self.rnd.sample(ok, len(ok)):
            text = self.render(re.sub(r"\{(a_ok|a_yes|a_sorry)\}", lambda m: self.a["tokens"][m[1]][0], w))
            if not re.search(r"[{}<>|]|None", text) and len(text.split()) >= 3:
                return text
        return None

    def new_enquiry(self, levels, tyres, skeleton, unclear):
        b, rnd, st, a, slot, site = self.b, self.rnd, self.st, self.a, self.slot, self.site
        L = st["L"] = dict(levels)
        if unclear == "unresolved":
            L["need_discovery"], L["asked_for_booking"] = min(L["need_discovery"], 1), min(L["asked_for_booking"], 1)
        accounts = [x for x in ACCOUNTS_AT[site]]
        for _ in range(500):
            for k, p in (("known", 0.35), ("price_asked", 0.60), ("ot_na", 0.15), ("doubt", 0.45)):
                st[k] = rnd.random() < p
            fits = [sk for sk in b.ne if all(sk["fits"][k] is None or sk["fits"][k] == st[k] for k in ("price_asked", "doubt", "known", "ot_na"))
                    and L["asked_for_booking"] in sk["fits"]["booking"] and (sk.get("vehicle_class") != "van" or accounts)
                    and (sk["id"] != "NE14" or tyres) and (not skeleton or sk["id"] in skeleton)
                    and (not unclear or (any(x["role"] == "open" for x in sk["beats"]) and sk.get("vehicle_class") != "van"))]
            if fits:
                break
        sk = rnd.choices(fits, weights=[s.get("weight", 1.0) for s in fits])[0]
        company = b.accounts[rnd.choice(accounts)] if sk.get("vehicle_class") == "van" else None
        pool = [j for j in b.jobs if (sk["job_filter"] is None or j["key"] in sk["job_filter"]) and (j["key"] != "fleet_pm" or company)
                and (not company or b.units(company, j["key"]))
                and (j["key"] != "seasonal_tyres" or (tyres and sk["job_filter"] is not None))]
        job = rnd.choices(pool, weights=[b.share(j, self.day) * (4 if j["key"] == "fleet_pm" else 1) for j in pool])[0]
        if unclear:
            ops = [u for u in b.unclear if "new_enquiry" in u["applies_to"] and (u["resolves_to"] == "need" or sk["job_filter"] is None
                                                                               or u["resolves_to"] in sk["job_filter"])]
            kinds = [k for k in ("vague", "wrong_thing", "two_in_one", "wrong_way_round") if any(u["kind"] == k for u in ops)]
            kind = b.pick(kinds, key="unclear kind")
            st["unclear"], st["unresolved"] = rnd.choice([u for u in ops if u["kind"] == kind]), unclear == "unresolved"
            if st["unclear"]["resolves_to"] != "need":
                job = next(j for j in b.jobs if j["key"] == st["unclear"]["resolves_to"])
        if company:
            vk = "driver"
        else:
            weights = {"terse": 20, "chatty": 18, "anxious": 14, "price_shopper": 14, "elderly": 12, "angry": 8}
            vf = sk["voice_filter"] or list(weights)
            vk = rnd.choices(vf, weights=[weights.get(x, 10) for x in vf])[0]
        v = self.v = b.voices[vk]
        ctx = self.ctx = b.context(slot, site, self.day, self.hour, self.phone, job, v, company)
        b.set_job(ctx, job, self.day, company=bool(company and company["id"] in ("A1", "A2")))
        if sk.get("second_job"):
            b.set_job(ctx, rnd.choice([j for j in b.jobs if j["key"] not in (job["key"], "fleet_pm", "pre_purchase", "seasonal_tyres")
                                       and b.beside(j, ctx, self.day)]), self.day, second=True)
        for check, due in (("name_and_number", not st["known"]), ("price_with_next_step", st["price_asked"]), ("offered_time", not st["ot_na"]),
                           ("objection", st["doubt"])):
            if not due:
                L[check] = None
        if st["known"] and L["need_discovery"] == 1:
            L["need_discovery"] = 2 if rnd.random() < 0.5 else 0  # the car is on file: the one question left is the level-2 one
        st["recap_raw"] = L["recap"]
        L["recap"] = L["recap"] if L["asked_for_booking"] == 2 else None
        st["agreed"] = L["asked_for_booking"] == 2
        st["tatar"] = "start" if site == "west" and not company and rnd.random() < b.forms["west_tatar"]["p"] else False
        ctx["time_1"], ctx["time_2"] = b.two_times(slot, self.day, self.hour)
        objection = None
        if st["doubt"]:
            typ = sk["doubt"] or rnd.choice([o["type"] for o in job["objections"]])
            if typ in ("price", "compare") and (not st["price_asked"] or L["price_with_next_step"] == 0):
                typ = "think"  # a price doubt needs a price said
            objection = dict(rnd.choice([o for o in job["objections"] if o["type"] == typ] or b.generic.get(typ) or job["objections"]))
            ctx.update(objection_probe=objection["probe"], objection_answer=objection["answer_2"])
        need = "vague" if L["need_discovery"] == 0 else rnd.choices(["accurate", "vague", "wrong"], weights=[55, 30, 15])[0]
        ctx["need"] = b.pick([c["need"] for c in job["customer_says"] if c["kind"] == need], ctx)
        beats = list(sk["beats"])
        turn = next((i for i, x in enumerate(beats) if x["role"] == ("price" if st["price_asked"] else "offer_time")), None)
        if need == "wrong" and turn is not None and not any(x["role"] == "explain" for x in beats):
            beats.insert(turn, {"who": "A", "role": "explain"})  # the advisor says what it is before the price or the time names the work
        if st["price_asked"] and rnd.random() < (0.15 if slot in ("7", "17") else 0.05):
            beats.insert(next(i for i, x in enumerate(beats) if x["role"] == "price"), {"who": "A", "role": "hold"})
        groups, first, times, answers = {}, True, 0, []
        for x in beats:
            r, g = x["role"], x.get("group")
            if g:
                if g not in groups:
                    groups[g] = rnd.random() < x.get("p", 1.0) and self.when(x.get("when")) and not (
                        g.startswith("name") and (st["known"] or (L["name_and_number"] or 0) < 1))
                if not groups[g]:
                    continue
            elif rnd.random() >= x.get("p", 1.0) or not self.when(x.get("when")):
                continue
            bl = L["asked_for_booking"]
            if x["who"] == "A":
                if r == "greeting":
                    self.greeting(L["greeting"])
                elif r == "recognise":
                    if st["known"]:
                        st["name_known"] = True
                        self.move("recognise")
                elif r == "ask_car":
                    if not st["known"]:
                        lv = min(L["need_discovery"], 1)
                        self.AG(self.own("need_discovery", lv), "need_discovery", lv)
                elif r == "ask_more":
                    if L["need_discovery"] == 2 and not st["unclear"]:
                        ctx["job_question"] = ctx["job_question"] or "?"
                        w = self.own("need_discovery", 2, prefer=None if job.get("symptom", True) else "{job_question}")
                        answers = job["since_answers"]
                        if "{job_question}" in w:
                            q = rnd.choice(job["questions"])
                            ctx["job_question"], answers = q["q"], q["answers"]
                        self.AG(w, "need_discovery", 2)
                elif r == "price":
                    if st["price_asked"]:
                        lv = L["price_with_next_step"]
                        ctx["next_step"] = "" if st["ot_na"] and ctx["time_chosen"] else b.pick(a["moves"]["next_step"])
                        self.A(self.own("price_with_next_step", lv, "{inspection_line}" if sk.get("price_mode") == "inspection" and lv == 2 else None),
                               "price_with_next_step", lv)
                elif r == "offer_time":
                    if not st["ot_na"]:
                        w = self.own("offered_time", L["offered_time"])
                        times = 0 if not w or w == "<skip>" else 2 if "{time_2" in w else 1 if "{time_1" in w else 0
                        self.AG(w, "offered_time", L["offered_time"])
                elif r == "probe":
                    if st["doubt"] and L["objection"] == 2:
                        self.move("probe")
                elif r == "objection":
                    if st["doubt"]:
                        lv = L["objection"]
                        fits_own = objection["type"] in ("price", "compare") or (lv == 0 and not objection.get("_asked"))
                        self.A(objection[f"answer_{lv}"] if lv in (0, 1) and (not fits_own or rnd.random() < 0.6) else self.own("objection", lv),
                               "objection", lv)
                elif r == "booking":
                    if bl == 2 and not ctx["time_chosen"]:
                        ctx["time_chosen"] = ctx["time_1"]
                    if bl == 1:
                        ws = a["checks"]["asked_for_booking"]["1"]
                        w = b.pick(ws, key=(slot, "asked_for_booking", "1"))
                        st["callback"] = ws.index(w) >= 2
                        self.AG(w, "asked_for_booking", 1)
                    else:
                        self.A(self.own("asked_for_booking", bl), "asked_for_booking", bl)
                        st["heard"] = st["heard"] or bl == 2
                elif r in ("ask_name", "ask_number"):
                    self.AG(b.pick(a["moves"][r], ctx), "name_and_number", 1)
                elif r == "confirm_number":
                    lv = L["name_and_number"]
                    if lv is not None and (lv or bl == 2):
                        self.A(self.own("name_and_number", lv), "name_and_number", lv)
                elif r == "recap":
                    if L["recap"] is not None:
                        self.A(self.own("recap", L["recap"]), "recap", L["recap"])
                    elif st["agreed"] and st["callback"] and (st["recap_raw"] or 0) >= 1:
                        self.move("recap_step", "recap", 1)
                elif r == "hold":
                    self.move("hold")
                    self.move("back_from_hold")
                elif r == "closing":
                    t = b.pick(a["moves"]["closing_booked" if bl == 2 else "closing_callback" if st["agreed"] and st["callback"] else "closing_open"], ctx)
                    self.A(rnd.choice(a["moves"]["tatar"]["bye"]) if st["tatar"] is True and a["moves"].get("tatar") else t)
                elif r == "say":
                    self.say_beat(x)
                else:  # ack, explain, duration
                    self.move(r)
            elif r == "open":
                if not st["unclear"]:
                    self.C(self.tatar_open(b.pick(v["open_price"] if st["price_asked"] else v["open_booking"], ctx)))
                elif not self.unclear_open(L["need_discovery"]):
                    u = st["unclear"]
                    if bl == 1:
                        self.A(a["checks"]["asked_for_booking"]["1"][rnd.randrange(2)], "asked_for_booking", 1)
                        self.C(self.wrap(b.pick(u["unresolved_end"])))
                    else:
                        self.C(self.wrap(b.pick(u["unresolved_end"])))
                        self.A(self.own("asked_for_booking", 0), "asked_for_booking", 0)
                    self.move("closing_open")
                    break
                first = False
            elif r == "give_car":
                if L["need_discovery"] >= 1 and not st["known"]:
                    self.C(b.pick(v["give_car"], ctx))
                    st["car_known"] = True
            elif r == "answer":
                if answers and not st["unclear"]:
                    self.C(self.wrap(b.pick(answers), tail=True))
            elif r == "react_price":
                if st["price_asked"]:
                    self.C(b.pick(v["react_price"] if L["price_with_next_step"] else v["react_no_price"], ctx))
            elif r == "name_time_first":
                ctx["time_chosen"] = ctx["time_1"]
                st["named_time"] = True
                self.C(b.pick(v["name_own_time"], ctx))
            elif r == "respond_offer":
                if bl == 2 and ctx["time_chosen"] and st["ot_na"]:
                    continue
                if x.get("force") == "pick_of_two" or (bl == 2 and times == 2):
                    ctx["time_chosen"] = b.chosen_of_two(ctx)
                    self.C(b.pick(v["pick_of_two"], ctx))
                elif bl == 2:
                    ctx["time_chosen"] = ctx["time_1"]
                    st["named_time"] = times == 0
                    self.C(b.pick(v["accept_one" if times else "name_own_time"], ctx))
                else:
                    self.C(b.pick(v["pause" if bl else "will_call"], ctx))
            elif r == "after_booking":
                if bl == 1:
                    st["agreed"] = st["callback"] = st["callback"] and rnd.random() < 0.6
                    self.C(b.pick(v["accept_callback" if st["callback"] else "decline"], ctx))
            elif r == "doubt":
                if st["doubt"]:
                    t = b.pick(objection["customer"])
                    objection["_asked"] = "?" in t
                    lead = b.pick(v.get("doubt_" + objection["type"]) or v["doubt_price"])
                    if rnd.random() < 0.4 and lead.split()[0].strip(".,!?").lower() != t.split()[0].strip(".,!?").lower():
                        t = lead + " " + t
                    self.C(t)
                    st["doubt_line"] = len(self.lines) - 1
            elif r == "probe_reply":
                if st["doubt"] and L["objection"] == 2:
                    self.C(b.pick(objection["probe_reply"], ctx))
            elif r == "after_objection":
                if st["doubt"]:
                    self.C(b.pick(v["after_answer_ok" if bl >= 1 else "after_answer_unsure"], ctx))
            elif r == "give_name":
                self.C(b.pick(v[r], ctx))
                st["name_known"] = True
            elif r == "thanks_bye":
                self.C(rnd.choice(b.forms["west_tatar"]["bye"]) if st["tatar"] is True else b.pick(v[r], ctx))
            elif r == "say":
                line = b.pick(x["say"], ctx)
                st["pair_idx"] = x["say"].index(line)
                self.C(self.tatar_open(self.wrap(line, True)) if first else self.wrap(line))
                first = False
                st["name_known"] = st["name_known"] or bool(x.get("names"))
            else:  # give_number, ask_duration, backchannel, yes, no, maybe
                self.C(b.pick(v[r], ctx))
        return self.enquiry_made(sk, job, vk, L)

    def enquiry_made(self, sk, job, vk, L):
        st = self.st
        booked = L["asked_for_booking"] == 2
        # a caller who is not booked says they will call, but for the information call with no doubt voiced
        outcome = "visit_agreed" if booked else "callback_promised" if st["agreed"] and st["callback"] else \
            "no_visit" if sk.get("no_visit_reason") and not st["doubt"] else "customer_will_call"
        tags = [t for t, on in (("quoted", (L["price_with_next_step"] or 0) >= 1), ("price_objection", st["doubt"] and sk["doubt"] in ("price", "compare"))) if on]
        if not st["agreed"]:
            L["recap"] = None
        na = {}
        if L["name_and_number"] is None:
            na["name_and_number"] = "known"
        if L["price_with_next_step"] is None or (st["unresolved"] and "price_with_next_step" not in self.proof):
            na["price_with_next_step"] = "no_price_asked"
        if L["offered_time"] is None or (st["unresolved"] and "offered_time" not in self.proof):
            na["offered_time"] = "named_time" if st.get("named_time") else "no_visit_needed"
        if L["objection"] is None or (st["unresolved"] and "objection" not in self.proof):
            na["objection"] = "no_doubt"
        if not st["agreed"]:
            na["recap"] = "will_call" if outcome == "customer_will_call" else "no_agreement"
        return self.made("new_enquiry", type="new_enquiry", skeleton=sk["id"], job=job["key"], voice=vk, levels=L, outcome=outcome, tags=tags,
                         no_visit_reason=sk["no_visit_reason"] if outcome == "no_visit" else None, na=na, better=self.better)

    def other(self, kind, levels, skeleton, unclear, repeat, same):
        """Everything but a new enquiry: a car in work, a supplier, a wrong number, another caller, a call the shop places."""
        b, rnd, st, slot, site, forms = self.b, self.rnd, self.st, self.slot, self.site, self.b.forms
        here = lambda s: [x for x in b.vendors if x["id"] in (s.get("vendors") or []) and site in x.get("serves", [])]  # noqa: E731
        pool = b.ej if kind == "existing_job" else [s for s in b.oth[kind] if not s.get("vendors") or here(s)]
        pool = [s for s in pool if (s["id"] in skeleton if skeleton else not (slot == "22" and s["id"] == "EJ24"))
                and (bool(repeat) or "repeat_caller" not in s.get("tags", []))]
        sk = b.pick_skeleton(pool, f"{kind} skeletons" + (" " + ",".join(skeleton) if skeleton else ""))
        jobs = [j for j in b.jobs if j["key"] not in ("fleet_pm", "pre_purchase", "seasonal_tyres")]
        if sk.get("kind") == "part_late" or sk["id"] in ("SU02", "SU05", "OB08", "OB09", "OT04"):
            jobs = [j for j in jobs if j.get("part")]
        job = rnd.choices(jobs, weights=[b.share(j, self.day) for j in jobs])[0]
        if same:
            job = next(j for j in b.jobs if j["key"] == same["job"])
        party = sk.get("party", "customer")
        customer = party == "customer" or kind == "existing_job"
        cross = sk.get("kind") in ("complaint", "comeback", "bill") or "repeat_caller" in sk.get("tags", [])
        vk = rnd.choices(["terse", "chatty", "anxious", "price_shopper", "elderly", "angry"], weights=[20, 18, 12, 6, 12, 30 if cross else 6])[0]
        if sk.get("voice_filter"):
            vk = rnd.choice(sk["voice_filter"])
        if same:
            vk = same["voice"]
        v = self.v = b.voices[vk]
        ctx = self.ctx = b.context(slot, site, self.day, self.hour, self.phone, job, v)
        b.set_job(ctx, job, self.day)
        if same:  # the same caller, car and work as the call this one follows
            ctx.update({k: same["ctx"][k] for k in ("_c", "customer_first", "customer_last", "customer_title", "car_make", "car_model", "cls", "job_said",
                                                    "job_inf", "job_do", "bill_total", "car_year_short", "car_year_said")})
        ahead = [h for h in forms["hours"] if h.endswith(":00") and self.hour + 2 <= int(h[:2]) <= 19]
        tomorrow = b.open_after(self.day)
        ctx["time_1"], ctx["time_2"] = b.two_times(slot, self.day, self.hour)
        ctx["time_chosen"] = b.time_val(0, rnd.choice(ahead), self.day) if ahead and sk.get("agreed_time") != "next_day" and (
            rnd.random() < 0.6 or sk["id"] in ("OB01", "OB02", "OB03")) else b.time_val(tomorrow, rnd.choice(["10:00", "12:00", "17:00", "18:00", "09:00"]), self.day)
        ctx["old_time"] = b.time_val(tomorrow, rnd.choice(["09:00", "10:00", "11:00", "14:00", "16:00"]), self.day)
        if sk.get("vendors"):
            vendor = rnd.choice(here(sk))
            ctx["vendor_name"], ctx["_vendor"] = vendor["name"], vendor["id"]
        ctx["need"] = rnd.choice([c["need"] for c in job["customer_says"] if c["kind"] == "accurate"])
        if job.get("part"):
            ctx["part_name"] = {"": job["part"]["nom"], "acc": job["part"]["acc"]}
        if sk["id"] in ("EJ10", "OB04"):
            ctx["bill_total"] = ctx["_found_total"]
        agreed = bool(sk.get("agreed"))
        sheet = levels or b.levels(slot, 1.0)
        L = st["L"] = {"greeting": sheet["greeting"], "recap": sheet["recap"] if agreed else None, "need_discovery": sheet["need_discovery"]}
        st["agreed"], st["car_known"] = agreed, True
        if unclear:
            ops = [u for u in b.unclear if "existing_job" in u["applies_to"] and (not u.get("existing_fits") or sk["kind"] in u["existing_fits"])]
            if ops:
                st["unclear"] = rnd.choice(ops)
                ctx["need"] = rnd.choice(next(x for x in sk["beats"] if x["who"] == "C" and x["role"] == "say")["say"])
        first, callback, recap = True, sk.get("recap_kind") == "callback", sk.get("recap") or {}
        for x in sk["beats"]:
            r = x["role"]
            if rnd.random() >= x.get("p", 1.0):
                continue
            if x["who"] == "A":
                if r == "greeting":
                    self.greeting(L["greeting"])
                elif r == "outbound_open":
                    st["name_known"] = st["heard"] = True
                    self.move(r)
                elif r == "lookup":
                    self.move(r)
                elif r == "recap":
                    if L["recap"] is None:
                        continue
                    if callback:
                        if L["recap"]:
                            L["recap"] = 1
                            self.move("recap_step", "recap", 1)
                        continue
                    keep = ctx["job_do"], ctx["job_said"]
                    if recap:
                        k = rnd.randrange(len(recap["do"]))
                        ctx["job_do"], ctx["job_said"] = recap["do"][k], {"": recap["said"][k], "na": recap["said"][k]}
                    self.A(self.own("recap", L["recap"]), "recap", L["recap"])
                    ctx["job_do"], ctx["job_said"] = keep
                elif r == "closing":
                    self.move({"visit_agreed": "closing_booked", "callback_promised": "closing_callback"}.get(sk.get("outcome"), "closing_open"))
                elif r == "say":
                    self.say_beat(x)
            elif r == "say":
                if first and st["unclear"]:
                    self.unclear_open(L["need_discovery"])
                else:
                    line = b.pick(x["say"], ctx)
                    st["pair_idx"] = x["say"].index(line)
                    self.C(self.wrap(line, first) if customer and kind != "outbound" else line)
                first = False
                st["name_known"] = st["name_known"] or bool(x.get("names"))
            elif r == "respond_offer":
                ctx["time_chosen"] = b.chosen_of_two(ctx)
                self.C(b.pick(v["pick_of_two"], ctx))
            elif r in v:
                self.C(b.pick(v[r], ctx))
        outcome = sk.get("outcome")
        na = {} if agreed or kind != "existing_job" or outcome == "visit_agreed" else {"recap": "will_call" if outcome == "customer_will_call" else "no_agreement"}
        return self.made(kind, type=sk.get("type", kind), skeleton=sk["id"], job=job["key"], voice=vk, levels=L, outcome=outcome, na=na,
                         tags=[t for t in sk.get("tags", []) if t != "repeat_caller"], no_visit_reason=sk.get("no_visit_reason"), better=self.better)
