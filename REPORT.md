# Bonrein mission report (2026-12-21)

**What changed and how to see it.** Run `run.bat`, open http://localhost:8000/me. Drop any bank statement on the first screen to see where your money went without saving anything. Then set up a passkey or authenticator app, and the four screens fill in: **Home** (net worth, what changed since you last looked, goals), **Money** (5-second add, forward budget, imports, repeating charges), **Invest** (holdings with how fresh each price is, your portfolio replayed through 2008 and 2020), **Plan** (goals, decision journal, privacy). **Pro** opens the existing IB suite.

**Model accuracy (final test, opened once, 21 markets it never saw, 2020-2026, ~560,000 predictions each):**
- Direction, 5 days ahead: right **51 times in 100**; the best simple rule ("always up") is also **51**. At 1 day: 50.7 vs 48.7. At 20 days: 52.8 vs 52.8. **Do not trust the up/down call.** It is a coin toss, and the app will say so.
- Range: the real price lands in the 80% range **79-81% of the time** in every horizon (77.8-83.4% in every market). **Trust the range.**
- Typical miss of the middle line: 1.6% at 1 day, 3.7% at 5 days, 7.7% at 20 days. On a Rs 1,000 stock that is **Rs 16, Rs 37, Rs 77**, no better than assuming no change.

**Proven:** 390 tests pass. Net worth matches a hand-totalled household to the paisa (-Rs 22,45,864.62). Importing the same 261-row statement twice adds 0 duplicates. 100,000-row CSV imports in 3.9 s (was 7.3 s). Every number carries Live / Delayed / End of day / Stale / No data / Your entry, and a broken feed shows "No price, shown at cost", never a made-up price. The vault is AES-256 (SQLCipher) with the key in Windows Credential Manager. Screens were checked in light and dark at phone and desktop size (`_backup/shots_me_v2`).

**Also done:** the forecast card in World View (open any stock), an income-tax estimate, an outside attack review (2 holes fixed) and a "never bought a share" review that explained the forecast correctly.

**Still fails / not built:** the insurance policies view, a design pass on the IB pages, and the World View phone layout (partly fixed).

**Needs you (NEEDS_ME.md):** a broker API key for true live prices, an NSE data licence for announcements, your choice of news RSS, an IBJA licence for Indian retail gold, and trusting a certificate to use it on your phone.

**One idea from your own code worth learning:** `tracker/feeds/base.py` `freshness()`. One small function decides whether any number may call itself "Live", and it refuses whenever the market is closed or the data is too old. Putting honesty in one place means no screen can accidentally lie.
