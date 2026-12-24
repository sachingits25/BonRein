# Bonrein mission report (2026-12-24)

**What changed and how to see it.** Run `run.bat` (it installs itself the first time) and click **My money**. Drop a bank statement on the first screen. After a passkey or authenticator app: **Home**, **Money**, **Invest** and **Plan**. **World View**: open any stock for its forecast.

**Model accuracy (final test, opened once, 21 markets it never saw, 2020-2026):**
- Direction, 5 days ahead: right **51 times in 100**. The best simple rule ("always up") also gets **51**. **Don't trust the up/down call.**
- Range: the real price lands inside the 80% range **79-81% of the time** at every horizon. **Trust the range.**
- Typical miss: 1.6% / 3.7% / 7.7% at 1 / 5 / 20 days. On a Rs 1,000 stock that is **Rs 16 / 37 / 77**, no better than assuming no change.

**Proven:** 563 tests pass. Net worth matches a hand-totalled household to the paisa. Importing the same statement twice adds 0 duplicates. Every number shows its freshness; a dead feed never looks live. The vault is AES-256 (SQLCipher) with its key in Windows Credential Manager. Four attack reviews found 11 holes (none critical, one high), all fixed and tested. Every screen fits a 390 px phone.

**Still fails / not built:** nothing known. A second pass through all ten views fixed 19 problems, including chart dates a day early in India, dividend yields 100x too high, typed-text formulas running in Excel exports, other websites able to post to the IB suite, card spends read as income, and PDF/CAS imports missing on a new computer. A third pass has so far fixed 23 more, including a forecast backtest that peeked at its test data, newest-first PDF statements, and two ways around the new phone mode's lock. The up-chance's 2-3 point excess on unseen markets is the 2020-2026 period, not the model (EXPERIMENTS.md).

**Needs you (NEEDS_ME.md):** an NSE data licence (announcements), a news RSS feed, an IBJA licence (retail gold) and installing a certificate to use My money on your phone (`run_secure.bat`).

**One idea from your own code worth learning:** `tracker/feeds/base.py` `freshness()`. One function decides whether a number may call itself "Live" and refuses when the market is closed or the data is old, so no screen can lie by accident.
