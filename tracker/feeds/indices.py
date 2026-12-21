"""Market indices via Yahoo (free, delayed, no key)."""
from __future__ import annotations

from .stocks import YahooBase

#: display name -> Yahoo symbol
INDICES = {
    "Nifty 50": "^NSEI",
    "Sensex": "^BSESN",
    "Bank Nifty": "^NSEBANK",
    "India VIX": "^INDIAVIX",
    "S&P 500": "^GSPC",
    "Nasdaq": "^IXIC",
}


class Indices(YahooBase):
    """``fetch()`` returns every index it can; failures are listed in ``self.errors``."""

    name = "indices"
    kind = "delayed"
    symbol_map = INDICES
