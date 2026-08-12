"""Estimated USD notional for forex pairs.

Spot FX is over-the-counter. There is no consolidated tape and no public,
key-less source that publishes traded volume per pair — the research behind
this file checked CME (blocked at the WAF), CFTC COT (weekly open interest,
not volume), Dukascopy tick files (right data, unreliable service), TrueFX
(no volume field) and fiat-fiat pairs on crypto exchanges (five orders of
magnitude below the real market). So the number produced here is an estimate,
and the UI is required to say so.

    notional(pair, window) = turnover_bis(pair)
                             × Σ hourly_liquidity(pair, hour) / 24
                             × measured_activity(candles)

The first factor is published survey data, the second is a deterministic
session profile, and the third is measured from the candles we already fetched
so holidays and dead weekends collapse on their own.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Dict, List, Optional, Sequence, Tuple

from .models import Candle

# ---------------------------------------------------------------------------
# Published turnover
# ---------------------------------------------------------------------------

# BIS Triennial Central Bank Survey 2025, Table 5, "OTC foreign exchange
# turnover by currency pair", net-net basis, daily averages in April 2025, in
# USD billions. Read from the published report and cross-checked against the
# companion spreadsheet, which agree to the decimal.
#   https://www.bis.org/statistics/rpfx25_fx.pdf         (Table 5, page 15)
#   https://www.bis.org/statistics/rpfx25_fx_tables.xlsx (sheet "5")
# All currency pairs, 2025: 9595.5 bn/day.
BIS_2025_USD_BILLIONS: Dict[str, float] = {
    "EUR/USD": 2033.3,
    "USD/JPY": 1372.0,
    "USD/CNY": 781.3,
    "GBP/USD": 731.1,
    "USD/CAD": 505.1,
    "AUD/USD": 466.9,
    "USD/CHF": 466.5,
    "USD/HKD": 346.7,
    "USD/SGD": 214.7,
    "USD/INR": 181.3,
    "EUR/GBP": 168.6,
    "USD/KRW": 165.4,
    "USD/MXN": 140.1,
    "NZD/USD": 117.9,
    "USD/TWD": 113.6,
    "USD/SEK": 101.8,
    "EUR/JPY": 98.7,
    "EUR/CHF": 97.0,
    "USD/BRL": 85.9,
    "USD/NOK": 83.5,
    "USD/ZAR": 71.5,
    "USD/TRY": 44.6,
    "USD/PLN": 43.9,
    "AUD/JPY": 35.2,
    "EUR/AUD": 31.1,
    "EUR/CAD": 22.1,
    "USD/MYR": 12.8,
    "CAD/JPY": 8.5,
}

BIS_TOTAL_USD_BILLIONS = 9595.5

# Table 5 only breaks out crosses with USD, EUR or JPY on one leg. Everything
# else falls back to the geometric mean of both legs against USD, damped by a
# constant calibrated on the crosses the survey *does* publish: the median of
# turnover(A/B) ÷ sqrt(turnover(A/USD) × turnover(B/USD)) over EUR/GBP,
# EUR/JPY, EUR/CHF, EUR/AUD, EUR/CAD, AUD/JPY and CAD/JPY.
CROSS_DAMPING = 0.044

TURNOVER_SOURCE = {
    "bis": "BIS Triennial Survey 2025 (net-net)",
    "derived": "derivado das duas pernas contra USD (regra calibrada no próprio BIS)",
}

# ---------------------------------------------------------------------------
# Intraday liquidity profile
# ---------------------------------------------------------------------------

# Each trading centre modelled as a smooth bump over UTC hours.
SESSIONS = {
    "tokyo": (1.5, 4.2),
    "london": (11.0, 4.6),
    "newyork": (15.5, 4.2),
}

# Where each currency's natural liquidity sits.
CURRENCY_CENTRES: Dict[str, Tuple[float, float, float]] = {
    "USD": (0.10, 0.30, 0.60),
    "EUR": (0.10, 0.65, 0.25),
    "GBP": (0.05, 0.75, 0.20),
    "CHF": (0.10, 0.70, 0.20),
    "JPY": (0.60, 0.25, 0.15),
    "AUD": (0.60, 0.25, 0.15),
    "NZD": (0.60, 0.25, 0.15),
    "CAD": (0.05, 0.20, 0.75),
    "MXN": (0.05, 0.20, 0.75),
    "BRL": (0.05, 0.20, 0.75),
    "CNY": (0.75, 0.20, 0.05),
    "HKD": (0.75, 0.20, 0.05),
    "SGD": (0.70, 0.25, 0.05),
    "KRW": (0.80, 0.15, 0.05),
    "INR": (0.70, 0.25, 0.05),
    "TRY": (0.15, 0.65, 0.20),
    "ZAR": (0.15, 0.65, 0.20),
    "XAU": (0.15, 0.40, 0.45),
    "XAG": (0.15, 0.40, 0.45),
}

DEFAULT_CENTRES = (0.25, 0.40, 0.35)

# The FX week runs from the Sydney open on Sunday to the New York close on
# Friday, both at 21:00 UTC.
WEEK_OPEN_HOUR = 21
WEEK_CLOSE_HOUR = 21


def _bump(hour: float, centre: float, width: float) -> float:
    delta = (hour - centre + 12.0) % 24.0 - 12.0
    return math.exp(-0.5 * (delta / width) ** 2)


def _centres_for(symbol: str) -> Tuple[float, float, float]:
    base, _, quote = symbol.partition("/")
    a = CURRENCY_CENTRES.get(base, DEFAULT_CENTRES)
    b = CURRENCY_CENTRES.get(quote, DEFAULT_CENTRES)
    return tuple((a[i] + b[i]) / 2.0 for i in range(3))  # type: ignore[return-value]


def hourly_profile(symbol: str) -> List[float]:
    """24 relative weights, normalised so a full trading day averages 1.0."""
    tokyo, london, newyork = _centres_for(symbol)
    raw = []
    for hour in range(24):
        value = (
            tokyo * _bump(hour, *SESSIONS["tokyo"])
            + london * _bump(hour, *SESSIONS["london"])
            + newyork * _bump(hour, *SESSIONS["newyork"])
        )
        raw.append(value + 0.05)
    mean = sum(raw) / 24.0
    return [value / mean for value in raw]


def market_is_open(moment: dt.datetime) -> bool:
    weekday = moment.weekday()  # Monday = 0
    hour = moment.hour
    if weekday == 5:
        return False
    if weekday == 6:
        return hour >= WEEK_OPEN_HOUR
    if weekday == 4:
        return hour < WEEK_CLOSE_HOUR
    return True


def base_turnover_usd_day(symbol: str) -> Tuple[Optional[float], str]:
    if symbol in BIS_2025_USD_BILLIONS:
        return BIS_2025_USD_BILLIONS[symbol] * 1e9, "bis"

    base, _, quote = symbol.partition("/")
    legs = []
    for code in (base, quote):
        if code == "USD":
            continue
        direct = BIS_2025_USD_BILLIONS.get(f"{code}/USD")
        inverse = BIS_2025_USD_BILLIONS.get(f"USD/{code}")
        value = direct if direct is not None else inverse
        if value is None:
            return None, "none"
        legs.append(value)
    if len(legs) != 2:
        return None, "none"
    geometric = math.sqrt(legs[0] * legs[1])
    return geometric * CROSS_DAMPING * 1e9, "derived"


def _measured_activity(candles: Sequence[Candle]) -> Tuple[float, float]:
    """Share of candles that actually printed a range, and the raw count."""
    if not candles:
        return 0.0, 0.0
    alive = sum(1 for c in candles if c.high > c.low)
    return alive / len(candles), float(alive)


def estimate(symbol: str, candles: Sequence[Candle], window_seconds: int) -> Dict[str, object]:
    """Best-effort USD notional traded in the analysis window."""
    turnover, basis = base_turnover_usd_day(symbol)
    if turnover is None:
        return {"notional": 0.0, "basis": "none", "open": False,
                "note": "Sem número de giro publicado para este par."}

    profile = hourly_profile(symbol)
    now = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
    hours = max(1, int(math.ceil(window_seconds / 3600.0)))

    liquidity = 0.0
    open_hours = 0
    for offset in range(hours):
        moment = now - dt.timedelta(hours=offset)
        if not market_is_open(moment):
            continue
        liquidity += profile[moment.hour]
        open_hours += 1

    market_open = market_is_open(dt.datetime.now(dt.timezone.utc))
    closed_window = open_hours == 0

    if closed_window:
        # Nothing traded in the window: show the pair at its typical weight and
        # let the UI flag the market as closed instead of drawing an empty map.
        liquidity = hours * 1.0

    live_share, _ = _measured_activity(candles)
    expected_share = (open_hours / hours) if hours else 1.0
    if closed_window or expected_share <= 0.05:
        activity = 1.0
        activity_measured = False
    else:
        activity = min(max(live_share / expected_share, 0.2), 1.5)
        activity_measured = True

    notional = turnover * (liquidity / 24.0) * activity

    note = (
        f"Notional estimado: giro publicado ({TURNOVER_SOURCE[basis]}) × perfil "
        f"horário de sessão × atividade medida nos candles."
    )
    if closed_window:
        note = (
            f"Mercado fechado na janela. Bolha dimensionada pelo giro típico "
            f"({TURNOVER_SOURCE[basis]}), sem ajuste de atividade."
        )

    return {
        "notional": notional,
        "basis": basis,
        "open": market_open,
        "closed_window": closed_window,
        "activity": activity,
        "activity_measured": activity_measured,
        "note": note,
    }
