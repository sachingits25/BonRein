"""Currency rates against INR via Yahoo (free, delayed, no key)."""
from __future__ import annotations

from .stocks import YahooBase

#: display pair -> Yahoo symbol. ``INR=X`` is USD/INR (rupees per dollar).
FX_PAIRS = {"USD/INR": "INR=X", "EUR/INR": "EURINR=X", "GBP/INR": "GBPINR=X"}


class FxRates(YahooBase):
    """USD/INR, EUR/INR, GBP/INR. ``fetch(["USD/INR"])`` or ``fetch()`` for all.
    Value = rupees per one unit of the foreign currency (float)."""

    name = "fx"
    kind = "delayed"
    symbol_map = FX_PAIRS
