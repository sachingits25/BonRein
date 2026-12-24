# Bonrein mission report (2026-12-24)

**What changed and how to see it.** Run `run.bat` (on a new computer it now installs itself on first run; then ready in about 15 seconds) and click **My money**. Drop a bank statement on the first screen (nothing is saved). Set up a passkey or authenticator app and four screens fill in: **Home** (net worth, since you last looked, goals), **Money** (5-second add, forward budget, imports), **Invest** (holdings with price freshness, 2008/2020 replay, insurance) and **Plan** (goals, tax, decision journal, privacy). **Pro** opens the IB suite. **World View**: open any stock for its forecast card.

**Model accuracy (final test, opened once, 21 markets it never saw, 2020-2026):**
- Direction, 5 days ahead: right **51 times in 100**. The best simple rule ("always up") also gets **51**. **Don't trust the up/down call.** The app says so on every forecast.
- Range: the real price lands inside the 80% range **79-81% of the time** at every horizon. **Trust the range.**
- Typical miss: 1.6% / 3.7% / 7.7% at 1 / 5 / 20 days. On a Rs 1,000 stock that is **Rs 16 / 37 / 77**, no better than assuming no change.

**Proven:** 543 tests pass. Net worth matches a hand-totalled household to the paisa. Importing the same statement twice adds 0 duplicates. Every number says Live, Delayed, End of day, Stale, No data or Your entry, and a dead feed never looks live. The vault is AES-256 (SQLCipher) with its key in Windows Credential Manager. Three attack reviews found 9 holes (none critical), all fixed and tested. A "never bought a share" reviewer explained the forecast correctly. Every screen fits a 390 px phone.

**Still fails / not built:** nothing known. A second pass through all ten views fixed 19 problems, among them: chart dates a day early in India, dividend yields 100x too high, typed-text formulas running in Excel exports, other websites able to post to the IB suite, card spends read as income, and PDF/CAS imports missing on a new computer. The up-chance's 2-3 point excess on unseen markets is the 2020-2026 period, not the model (EXPERIMENTS.md).

**Needs you (NEEDS_ME.md):** a broker API key (true live prices), an NSE data licence (announcements), a news RSS feed, an IBJA licence (retail gold) and a certificate to use the app on your phone.

**One idea from your own code worth learning:** `tracker/feeds/base.py` `freshness()`. One function decides whether a number may call itself "Live" and refuses when the market is closed or the data is old, so no screen can lie by accident.
