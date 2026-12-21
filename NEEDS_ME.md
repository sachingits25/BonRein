# Needs you

Things I must not do myself (money, accounts, your keys, publishing, files outside the project). Everything else is built around them with sample or recorded data.

| # | What | Why I can't | Exact steps for you |
|---|---|---|---|
| 1 | Live (tick-by-tick) Indian stock prices | Needs a paid broker API account and your keys | Open Zerodha Kite Connect (developers.kite.trade, ~₹500/month at time of writing; check), create an app, then in PowerShell: `py -c "import keyring; keyring.set_password('Bonrein feeds','BONREIN_KITE_API_KEY','<key>')"` and the same for `BONREIN_KITE_ACCESS_TOKEN` (expires daily). `pip install websocket-client`. Until then prices are labelled "Delayed" (Yahoo, ~15 min). |
| 2 | Live NSE announcements & results calendar | NSE's site terms forbid scraping; a data licence/vendor is needed | Get an NSE data licence or a vendor feed, then set `BONREIN_NSE_ANNOUNCEMENTS_URL`. Until then: bundled sample announcements, results dates from Yahoo. See tracker/feeds/KEYS.md. |
| 3 | A news RSS feed of your choice | Each publisher's terms must be read by you | Check the publisher allows personal RSS use, then set `BONREIN_RSS_URL`. |
| 4 | Indian retail gold rate (IBJA) | Needs an IBJA licence | Current gold value = international price × USD/INR, labelled "excl. duty & GST". |
| 5 | Using the app on your phone over Wi-Fi (TLS 1.3) | Trusting a certificate changes your devices' settings | Run `run_secure.bat` (once built), then install the printed certificate on your phone. On this computer, `http://localhost:8000` is already private (never leaves the machine). |
