# Needs you

Things I must not do myself (money, accounts, your keys, publishing, files outside the project). Everything else is built around them with sample or recorded data.

| # | What | Why I can't | Exact steps for you |
|---|---|---|---|
| 2 | Live NSE announcements & results calendar | NSE's site terms forbid scraping; a data licence/vendor is needed | Get an NSE data licence or a vendor feed, then set `BONREIN_NSE_ANNOUNCEMENTS_URL`. Until then: bundled sample announcements, results dates from Yahoo. See tracker/feeds/KEYS.md. |
| 3 | A news RSS feed of your choice | Each publisher's terms must be read by you | Check the publisher allows personal RSS use, then set `BONREIN_RSS_URL`. |
| 4 | Indian retail gold rate (IBJA) | Needs an IBJA licence | Current gold value = international price × USD/INR, labelled "excl. duty & GST". |
| 5 | Using the app on your phone over Wi-Fi (TLS 1.3) | Trusting a certificate changes your devices' settings | Run `run_secure.bat` (once built), then install the printed certificate on your phone. On this computer, `http://localhost:8000` is already private (never leaves the machine). |

## Set aside by you
- 2026-12-24: live tick-by-tick prices through a broker API (Zerodha Kite) — you said to ignore it. Prices stay "Delayed ~15 min" from Yahoo and every screen says so. The adapter slot in tracker/feeds is left in place, unused.
