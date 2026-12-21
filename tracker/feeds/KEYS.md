# Bonrein data feeds: keys and licences

Keys are read by `tracker.feeds.base.get_key(name)`:

1. the OS keychain through `keyring`, service **`Bonrein feeds`**, username = the variable name below;
2. otherwise the environment variable with the same name.

Keys are never read from a plain file. To store one in the keychain (Windows Credential Manager, macOS Keychain, Secret Service):

```
.venv\Scripts\python -m keyring set "Bonrein feeds" BONREIN_KITE_API_KEY
```

To remove it: `.venv\Scripts\python -m keyring del "Bonrein feeds" BONREIN_KITE_API_KEY`.

| Feed (REGISTRY name) | Key / licence? | Provider | Cost | Freshness |
|---|---|---|---|---|
| `yahoo_quotes`, `fx`, `indices`, `gold`, `yahoo_news` | No key | Yahoo Finance through `yfinance` (unofficial) | Free. Personal, non-commercial use only under Yahoo's terms; no redistribution | Delayed (NSE about 15 min) |
| `stocks` | No key for the Yahoo backup. The live primary needs a broker key | Broker first, then Yahoo | As below | Live if a broker is set up, otherwise Delayed |
| `broker_ws` | **Yes: API key and daily access token** | Zerodha Kite Connect (built in). Upstox and Angel One SmartAPI are skeleton only | Kite Connect: paid monthly subscription. Upstox and Angel One: check provider | Live |
| `amfi_nav` | No key | AMFI public `NAVAll.txt` | Free | End of day |
| `rbi_rates` | No key | RBI website "Current Rates" panel (HTML) | Free | End of day |
| `nse_announcements` | **Licence for live data**. It ships recorded sample data | NSE (website API blocks scripts; terms restrict automated use) | NSE data feeds are paid: check provider / licensed vendor | End of day (recorded) |
| `rss` | No key, but **check terms** | Any RSS/Atom feed you choose | Depends on publisher | Delayed |
| Indian retail gold (not built) | **Licence** | IBJA (India Bullion and Jewellers Association) | Check provider | n/a |

## Steps per feed

### Broker live ticks (`broker_ws`, primary of `stocks`): Zerodha Kite Connect
1. You need a Zerodha trading account. Sign in at https://developers.kite.trade and create an app. A subscription fee applies, so check the current price there. Set the redirect URL to `http://127.0.0.1`.
2. Copy the app's **API key** and store it:
   `python -m keyring set "Bonrein feeds" BONREIN_KITE_API_KEY`
3. Each trading day, complete Kite's login flow to get a `request_token`. Exchange it for an **access token** using your API secret (see Kite Connect docs, "Login flow"). Store the access token:
   `python -m keyring set "Bonrein feeds" BONREIN_KITE_ACCESS_TOKEN`
   Do not store the API secret in Bonrein. Access tokens expire daily.
4. Install the optional dependency: `pip install websocket-client`.
5. Give `BrokerWebSocket(instruments={"RELIANCE": 738561, ...})` the instrument tokens from Kite's instruments dump. Then start `feed.run()` in a background thread. `stock_feed()` uses the broker automatically once `BONREIN_KITE_API_KEY` is set. Until then it falls back to Yahoo.

Environment-variable fallback (for example in a terminal session): `set BONREIN_KITE_API_KEY=...` and `set BONREIN_KITE_ACCESS_TOKEN=...`.

### Upstox / Angel One SmartAPI (skeleton)
- Names reserved: `BONREIN_UPSTOX_API_KEY` / `BONREIN_UPSTOX_ACCESS_TOKEN`, `BONREIN_ANGEL_API_KEY` / `BONREIN_ANGEL_ACCESS_TOKEN`.
- Get the keys from the broker's developer portal (Upstox Developer API; Angel One SmartAPI). Check each provider for cost and terms.
- The WebSocket URL handshake is not implemented yet. `BrokerWebSocket("upstox")` raises `NeedsKey` without keys and `FeedError` with keys. Decode their tick messages into the normalised JSON tick shape that `parse_tick` accepts.

### NSE announcements live (`nse_announcements`)
- The default is the bundled recorded sample (`tracker/feeds/samples/nse_announcements.json`, **synthetic**).
- For live data, buy access from NSE (NSE data and analytics products) or from a licensed vendor. Then pass `NseAnnouncements(fetch_json=your_function)`, returning `{"announcements": [...], "event_calendar": [...]}` in NSE's JSON shape. Store any vendor key in the keychain under a name of your choice, read with `get_key`.
- Results dates without a licence: `yahoo_results_dates("RELIANCE.NS")` (Yahoo).

### RSS (`rss`)
- Read the publisher's terms first. Many forbid reuse in apps.
- Then set `BONREIN_RSS_URL` (environment variable; this is not a secret) or construct `RssFeed(url=...)`.
- Feeds that contain a DOCTYPE or ENTITY declaration are refused.

### IBJA retail gold rates (not implemented)
- IBJA publishes benchmark gold and silver rates. Using them in an app needs IBJA's permission or a subscription. Contact IBJA (check provider).
- Until then, `gold` shows the international price converted to INR per gram. It excludes import duty and GST.

### No-key feeds
- `amfi_nav`, `rbi_rates`, and the Yahoo feeds need nothing.
- Attribute the sources: "NAV: AMFI", "Rates: RBI / FBIL", "Prices: Yahoo Finance, delayed".
