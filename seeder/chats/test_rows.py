"""Both configurations' story chats read through the mapping without a database: the counts by channel and at T."""
import collections
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from seeder import inputs
from seeder.chats import rows

INBOXES = {"en": {"Chat": 16, "Telegram": 11}, "ru": {"Chat": 11, "Telegram": 8, "VK": 3, "Avito": 5}}
BUILD_TIMES = [
    "2026-11-13 10:30",
    *(f"{day} {time}" for day in ("2026-12-04", "2026-12-01", "2027-01-01")
      for time in ("00:05", "07:56", "10:23", "10:24")),
]


@pytest.mark.parametrize("cfg", ("en", "ru"))
@pytest.mark.parametrize("asked", BUILD_TIMES)
def test_every_chat_maps(cfg, asked):
    users = {s["slot"]: (1000 + i, s[f"username_{cfg}"]) for i, s in enumerate(inputs.load("tenant/ladder.json")["slots"])}
    who = {"account": 1, "inboxes": {"Chat": 1, "Telegram": 2, "VK": 3, "Avito": 4}, "bot": 1, "users": users, "service": "service", "resolve_days": 7}
    at = dt.datetime.fromisoformat(asked)
    home = ZoneInfo(inputs.value("geo.home_zone", cfg))
    asked_utc = at.replace(tzinfo=home).astimezone(rows.UTC).replace(tzinfo=None)
    built = rows.build(cfg, at, who)
    chats = built["chats"]
    assert collections.Counter(c["inbox"] for c in chats) == INBOXES[cfg]
    assert sorted(c["n"] for c in chats if c["status"] != "resolved") == [3, 5, 6, 7]
    assert [c["id"] for c in chats] == list(range(rows.BASE + 1, rows.BASE + 28))
    assert all(m["content"] for m in built["messages"])  # a line that is only a file is not loaded
    assert max(m["created_at"] for m in built["messages"]) <= built["T"] <= asked_utc
    assert all(d["at"] <= built["T"] for c in chats for d in c["drafts"])
    assert all(d["outcome"]["at"] <= built["T"] for c in chats for d in c["drafts"] if d["outcome"])
    if at.date() == dt.date(2026, 12, 4):
        # The English call in story 6 crosses the Thanksgiving closure on nearer dates.
        earlier = {"en": dt.date(2026, 11, 21), "ru": dt.date(2026, 12, 3)}
        assert built["day"] == (earlier[cfg] if at.time() < dt.time(10, 24) else at.date())
