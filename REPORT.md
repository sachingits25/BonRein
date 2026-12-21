# Bonrein mission report (2026-12-21)

**What changed and how to see it.** Run `run.bat` and open http://localhost:8000/me. Drop a bank statement on the first screen to see where your money went (nothing is saved). Then set up a passkey or authenticator app, and four screens fill in. **Home** shows net worth, what changed since you last looked, and goals. **Money** has a 5-second add, a forward budget that takes out insurance premiums due this month, imports and repeating charges. **Invest** shows holdings with how fresh each price is, your portfolio replayed through 2008 and 2020, and your insurance cover, premiums and renewals. **Plan** has goals, a tax estimate, the decision journal and privacy. **Pro** opens the IB suite. **World View** (`/world`): open any stock to see its forecast card.

**Model accuracy (final test, opened once, 21 markets it never saw, 2020-2026):**
- Direction, 5 days ahead: right **51 times in 100**. The best simple rule ("always up") also gets **51**. **Don't trust the up/down call.** The app says so on every forecast.
- Range: the real price lands inside the 80% range **79-81% of the time** at every horizon. **Trust the range.**
- Typical miss: 1.6% / 3.7% / 7.7% at 1 / 5 / 20 days. On a Rs 1,000 stock that is **Rs 16 / 37 / 77**, no better than assuming no change.

**Proven:** 433 tests pass. Net worth matches a hand-totalled household to the paisa. Importing the same statement twice adds 0 duplicates. Every number says Live, Delayed, End of day, Stale, No data or Your entry, and a dead feed never looks live. The vault is AES-256 (SQLCipher) with its key in Windows Credential Manager. Two outside attack reviews found 7 holes (none critical); all are fixed and tested. A "never bought a share" reviewer explained the forecast correctly. Every screen fits a 390 px phone.

**Still fails / not built:** nothing known from the five outcomes. Rounds so far fixed a wrong Rs 0 tax estimate, statements read 100x wrong, a 32-second IB load on slow phones and a forecast card with three different "today" prices.

**Needs you (NEEDS_ME.md):** a broker API key for true live prices, an NSE data licence for announcements, your choice of news RSS feed, an IBJA licence for Indian retail gold rates, and trusting a certificate to use the app on your phone.

**One idea from your own code worth learning:** `tracker/feeds/base.py` `freshness()`. One small function decides whether a number may call itself "Live", and it refuses when the market is closed or the data is old. Honesty lives in one place, so no screen can lie by accident.
