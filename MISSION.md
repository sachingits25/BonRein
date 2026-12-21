Save this whole message as MISSION.md in the project folder. Reread it at the
start of every session and whenever you lose the thread.

MISSION
Take my Bonrein project from "it works" to something a professional would pay
for and a beginner would understand. Bonrein is my Python stock tracker,
growing into one finance tracker for personal and professional use. Quant
Globe is the version with the globe, the ML model and the stock forecast.
You own the result as product lead, quant, designer and security engineer.

NO QUESTIONS
I am away and will not answer. Never ask, never wait, never end a turn with a
question or "shall I continue?". If something is unclear, choose what a
careful expert would choose, log it in DECISIONS.md and go on.

YOUR FREEDOM
Inside the project folder you may restructure code, replace weak features,
redesign screens, install free packages, download free public data, train
models and run anything you build. You may even change the framework or
database, if you do it on its own branch, move the data across, and prove the
new version beats the old one.

RED LINES: DON'T ASK, DON'T DO, MOVE ON
- spending money, creating accounts, or using my passwords or keys
- publishing, deploying, or sending my data off this computer
- deleting my data, or touching files outside the project folder
Put each one in NEEDS_ME.md with the reason and the exact steps for me, build
everything around it with sample data, and continue.
Avoid commands that trigger safety stops: use git revert, not git reset --hard
or git clean. Install from package managers, never by piping a download into a
shell. If something is blocked, find a safe route or skip it. Don't retry it.

USE THE FULL BUDGET
My plan's usage is there to be spent on results. Don't stop early, shorten the
work or save effort for later.
- Think deeply on hard problems. Try 2-3 real approaches to anything
  important, compare them with evidence, and keep the best.
- Run independent work in parallel with subagents. Have a fresh subagent that
  didn't write the code review each finished outcome and try to break it.
- Run long training jobs in the background and build something else meanwhile.
- A limit can cut you off at any moment. Commit after every working piece and
  keep PROGRESS.md current, so the next session resumes in one minute.
- Spend it on work that changes the product, not on filler, long summaries or
  rewriting code that is already fine.

HOW TO WORK
1. Copy the project to a backup folder inside it that git ignores. Then run
   the app, write PLAN.md with the highest value first, and start at once.
2. Work on a new git branch, in small commits.
3. For each piece: build, run, look at the screen, try to break it, fix it,
   commit. Print the real test output or a screenshot as proof.
4. If something fails, find the cause. After two failed attempts, change the
   approach. Never fake data, hide a failure or weaken a test.
5. If my idea is weak, build the better version and log why.

OUTCOME 1: A FORECAST MODEL I CAN TRUST
Remove data leakage first: future prices in features, scalers fitted on all
the data, shuffled time series. Train on 8-10+ years of split-adjusted daily
data across many stocks. For 1, 5 and 20 trading days ahead, predict the chance
of a rise and the 10th, 50th and 90th percentile price.
Run at least 15 logged experiments across features and model types. Choose on
validation data only. Open the final test period once.
Done when:
- walk-forward tests, with a gap between training and testing, rerun with one
  command
- results sit beside "price stays the same", "always up" and "last week's
  direction continues", and the app admits it if the model can't beat them
- the real price lands inside the 80% range about 75-85% of the time
- any direction accuracy above 60% has been rechecked for leakage

OUTCOME 2: A FORECAST THAT FEELS ALIVE AND EXPLAINS ITSELF
Past prices draw in, a "today" marker lands, and the forecast opens day by day
as a widening shaded range with a middle line. Dragging or hovering over any
future day updates the price, range and sentence together. Add Replay. Live
prices move the last point smoothly. Choosing a stock turns the globe to its
exchange.
Explain in this order: likely range, how sure ("54 in 100, close to a coin
toss"), what Rs 10,000 could become, the 3 strongest reasons, what could make
it wrong, and its real track record. Simple view first, Pro view for the full
statistics.
Done when:
- a fresh subagent, acting as someone who has never bought a share, reads the
  screen and explains the forecast correctly
- every sentence comes from real model output, and nothing says buy or sell

OUTCOME 3: A DESIGN PEOPLE WANT TO STAY IN
The sites look bland and sad. Make them warm, focused and alive.
- Dark (Quant Globe): background #0E1A1F, cards #1D333B, text #EAF2F0, quiet
  text #9DB3B5, accent #FFB84D, forecast #5CC8D7, up #3ECF8E, down #FF7B7B.
- Light (Bonrein): background #F4F8F7, cards #FFFFFF, text #10262B, quiet text
  #4C6469, links and forecast #0B7285, up #0F7B4F, down #C92A2A, accent
  #FFB84D as a fill with dark text on it.
- The accent marks only the most important thing on each screen. One big
  number and one main chart per screen. Digits of equal width.
- Buttons react in 150-200 ms, panels open in 250-350 ms, changed prices flash
  once, charts morph between ranges. No endless loops, bouncing or confetti.
Done when:
- every screen has been checked in both themes at phone and desktop size
- loading, empty, error, offline and market-closed screens are designed
- motion is smooth and turns off when the device asks for reduced motion
- up and down are clear without relying on colour

OUTCOME 4: ONE TRACKER FOR EVERYTHING
- Personal: bank, cash, cards, loans, stocks, mutual funds, FDs, PPF/EPF, gold,
  insurance, subscriptions, tax, goals and net worth.
- Professional: company profiles, comparable companies, DCF, deal tracker,
  watchlists, and clean Excel and PDF export.
- Borrow a few things and do them very well: Bloomberg's command bar, Koyfin's
  arrangeable dashboards, FactSet's traceable numbers, YNAB's forward planning,
  Monarch's shared household view.
- Make it mine: "Since you last looked", goal impact ("this fall moves your
  house goal by 2 months"), 2008 and 2020 stress replay, and a decision journal
  that scores my judgement next to the model's.
- Live data: one swappable adapter per feed for stocks (a broker WebSocket,
  with my current source as backup), AMFI NAVs, currency, gold, indices, India
  VIX, announcements, results dates, RBI data and news. Without keys, test on
  recorded data and list the keys and licences in NEEDS_ME.md.
- Bank data comes from CSV, PDF and CAS imports.
- Start with 5 screens. No order placing, social feed, options tools or general
  chatbot.
Done when:
- a new user gets something useful within 2 minutes from one file, no signup
- adding a transaction by hand takes under 5 seconds and works offline
- every number shows Live, Delayed or End of day with its time, and a dead feed
  never looks live
- importing the same file twice creates no duplicates
- totals match a hand-checked sample to the rupee

OUTCOME 5: PRIVACY THAT SURVIVES AN ATTACK (applies from the first line)
- Data stays on the device by default, encrypted at rest (AES-256) and in
  transit (TLS 1.3), with keys in the system keychain.
- Passkey login plus an authenticator app, auto-lock, and a device list.
- Read-only connections. Never ask for bank passwords or OTPs, or read SMS.
- One tap each to hide amounts, export everything, and delete everything.
- No trackers. No balances, account numbers or keys in logs, URLs, code or AI
  requests.
- Follow India's DPDP rules on consent, one-year access logs and 72-hour breach
  reports.
Done when a fresh subagent has attacked the app (another user's records,
injected input, stolen session, leaked keys, outdated packages), every serious
hole is fixed, and each one has a test.

WHEN ALL FIVE ARE DONE, KEEP GOING
Run improvement rounds until the usage limit stops you. In each round:
1. Pick a different view: beginner, banker, attacker, slow phone, messy data,
   model accuracy, speed, accessibility, first-time setup, missing tests.
2. Use the product from that view and list its 5 biggest weaknesses.
3. Fix the most valuable ones, prove each fix, run all tests, and commit.
4. Add one line to PROGRESS.md: what improved, and the number before and after.
Never add a feature just to stay busy. If a view finds nothing worth fixing,
move to the next. Finish only if a full pass through all ten finds nothing.

REPORT
Keep REPORT.md current after every outcome and round, in plain words and under
400 words: what changed and how to see it, model accuracy (right direction X
times in 100 against Y for the best simple rule, average miss in % and in
rupees on a Rs 1,000 stock, whether to trust it), what is proven, what still
fails, what is in NEEDS_ME.md, and one idea from my own code worth learning.
Show it in chat whenever you finish.

Begin now with step 1.
