# Seed v1: what v1 does not hold

Nothing here stops a build or a gate. Each line is a known limit of seed v1, not work in progress.

## Slice 1 (must be empty for Gate 0)

## Limits of v1

- A build more than a year from the nominal T falls back to an earlier instant on 36 English and 17 Russian days, at most seven days back: the cards' week-bound days carry no marker per day.
- Outside Gate 1's 22 days a build can read a statement red (seen: Russian 2027-02-08, two statements).
- A build from Monday to Thursday noon leaves out the trail steps and cards dated after T (`G-open-shift`; Russian also `G-weekly-callers`).
- The Russian board shows the product's English column names: the product reads only its own column file.
- East's wait from check-in to work in its first half year is recorded per build as an outcome, not held to a figure. Worst month at the nominal T: 0.46 days in English, 3.11 in Russian (a tyre-change window).
- In English the 2025 air-conditioning season starts in June, the seasonal hire's own month; "the season starts a month before the hire" shows in 2026 only.
- The senior operator's English brief has two points: the roster's one cover band shows no day short at east, while the ledger (`s5.week_off`) and card `G-cover-week-off` say one short. The Russian brief shows it.
- Before the price rise the generator rounds a drifted fluid price to 10 roubles; no statement reads prices before the rise.
- Story cards and pages quote design targets of the rows the build measures (the ledger rows marked `outcome`); the evals read the build's value from `manifest.<cfg>.json`.
- The generator keeps passes that fitted figures a band now covers (`waits`, `leave_hours`, `sold_value`).
- S05's claim that six days of leave cannot carry the lost hours has no rule a build can check.
- The Russian knowledge base says the drivers who hold a power of attorney are listed on the customer record; no file names them.
- Knowledge ranks, revisions and binaries; the Inbox lines other stores push live; `S16-review`'s attachment.
- `checks/check_calls.py --product` compares the stored scorecard version with the product's current one and reads 0 of 31; levels, scores and results agree.

## Needs a bank

- The Russian call bank is loaded (2026-12-02: `seeder/core/call_bank.py`, `calls_background.py`), without the seven named Tuesday-morning misses, the two judged auto-fails, assembler rules 4 and 9 and the recognition model. The English call bank and the chat banks are not loaded (they need an assembler and many-seed tests). Still out of v1, and not yet taken back in for Russian for that reason: threads `s3-missed-calls` and `s4-call-summary`, jobs `yesterday-three-numbers`, `missed-calls-today` and `my-call-backs`, the call-back points of briefs 1 and 6, the third point of brief 2, card `H-east-waiting`, and the calls named only in call-log notes.
- The attachment pool is not built. Three chat lines that were only a file are not loaded, and the replies that mention them remain: English chats 01 and 10 thank for a photo, Russian chat 06 names a voice message. Avatars wait on the same pool.
- Thread `s4-two-times` is loaded as its note turn only: nothing defines how many visits fit one booking time.
- Six months of history outside the shop database.

## Eval set v1.1

- The 363 backlog records of `evals/questions.*.json`; questions for calls and conversations; a fix round for the knowledge-base goldens; holdout questions; refusals that hide `customer.credit_limit` below middle rank.
- Conversation files: floating days that name no single day resolve to nothing, and week-bound days live in `seeder/clock.py`'s table, not in the files.
- The two Russian chat-bank checks multiply by 1.05; the English conversation build sources are behind eleven files.

## The owner (O)

- Read: seven of the eight implied team notes, slot 22's declined phone-greeting proposal and the question built on "Parts promises" are the assistant writer's inventions (eval records AS.05, AS.08, AS.16 wait on it).
- The fluid table needs a specialist's read in both languages (eval record KB.C3.4).
- Decided and standing: S1.8, S6.6 and S4.6 are expected refusals that fail until the product filters the call views; messengers are populated as designed.
- Russian to read: the date forms of `tenant/dates.json`; `APP_TITLE`; the seventeen reworded golden questions in `goldens/_build/gen_shop.py`; the third turn of thread `s2-discounts`; the walk-in record's name «Розничный покупатель» in the knowledge base; the `ru` half of `erp/texts.json`; `erp.customer.account_notes`; the ten assembled scripts of `calls/bank-ru/_README.md`.
- Research not confirmed on a primary page: the advance-receipt attribute (Russian); whether a part on a repair order is a "single article" in Tennessee (the 1,600 USD cap avoids it); four US benchmark rows stay designed.
- Kept as they are: Russian bills end in kopecks; `.example` e-mail addresses and 555 numbers on public pages.
