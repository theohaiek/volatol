"""Volatility estimators over OHLCV candles.

Every estimator returns a percentage. Range-based ones are annualised so that
different candle sizes stay comparable; ATR and window range are reported in
their natural units because that is how a trader reads them.
"""

from __future__ import annotations

import math
from typing import Iterable, List, Optional, Sequence

from .models import Candle

LN2 = math.log(2.0)


def _closes(candles: Sequence[Candle]) -> List[float]:
    return [c.close for c in candles]


def periods_per_year(candle_seconds: int, sessions_per_year_seconds: float) -> float:
    if candle_seconds <= 0:
        return 0.0
    return sessions_per_year_seconds / candle_seconds


def annualisation(candle_seconds: int, sessions_per_year_seconds: float) -> float:
    return math.sqrt(max(periods_per_year(candle_seconds, sessions_per_year_seconds), 0.0))


def log_returns(candles: Sequence[Candle]) -> List[float]:
    out: List[float] = []
    prev: Optional[float] = None
    for candle in candles:
        if candle.close > 0 and prev is not None and prev > 0:
            out.append(math.log(candle.close / prev))
        prev = candle.close if candle.close > 0 else prev
    return out


def true_ranges(candles: Sequence[Candle]) -> List[float]:
    out: List[float] = []
    prev_close: Optional[float] = None
    for candle in candles:
        high_low = candle.high - candle.low
        if prev_close is None:
            out.append(max(high_low, 0.0))
        else:
            out.append(max(high_low, abs(candle.high - prev_close), abs(candle.low - prev_close)))
        prev_close = candle.close
    return out


def wilder_atr(candles: Sequence[Candle], length: int = 14) -> Optional[float]:
    """Wilder's smoothed average true range, in price units."""
    ranges = true_ranges(candles)
    if len(ranges) < 2:
        return None
    length = max(1, min(length, len(ranges)))
    atr = sum(ranges[:length]) / length
    for value in ranges[length:]:
        atr = (atr * (length - 1) + value) / length
    return atr


def atr_percent(candles: Sequence[Candle], length: int = 14) -> Optional[float]:
    atr = wilder_atr(candles, length)
    if atr is None:
        return None
    reference = candles[-1].close or candles[-1].open
    if not reference:
        return None
    return atr / reference * 100.0


def realised_volatility(candles: Sequence[Candle], annualise: float) -> Optional[float]:
    returns = log_returns(candles)
    if len(returns) < 3:
        return None
    mean = sum(returns) / len(returns)
    variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    return math.sqrt(max(variance, 0.0)) * annualise * 100.0


def parkinson_volatility(candles: Sequence[Candle], annualise: float) -> Optional[float]:
    usable = [c for c in candles if c.high > 0 and c.low > 0 and c.high >= c.low]
    if len(usable) < 3:
        return None
    total = 0.0
    for candle in usable:
        total += math.log(candle.high / candle.low) ** 2
    variance = total / (4.0 * LN2 * len(usable))
    return math.sqrt(max(variance, 0.0)) * annualise * 100.0


def garman_klass_volatility(candles: Sequence[Candle], annualise: float) -> Optional[float]:
    usable = [c for c in candles if c.high > 0 and c.low > 0 and c.open > 0 and c.close > 0]
    if len(usable) < 3:
        return None
    total = 0.0
    for candle in usable:
        hl = math.log(candle.high / candle.low) ** 2
        co = math.log(candle.close / candle.open) ** 2
        total += 0.5 * hl - (2.0 * LN2 - 1.0) * co
    variance = max(total / len(usable), 0.0)
    return math.sqrt(variance) * annualise * 100.0


def window_range_percent(candles: Sequence[Candle]) -> Optional[float]:
    usable = [c for c in candles if c.high > 0 and c.low > 0]
    if not usable:
        return None
    high = max(c.high for c in usable)
    low = min(c.low for c in usable)
    if low <= 0:
        return None
    return (high - low) / low * 100.0


def close_to_close_move(candles: Sequence[Candle]) -> Optional[float]:
    usable = _closes(candles)
    if len(usable) < 2 or usable[0] <= 0:
        return None
    return (usable[-1] - usable[0]) / usable[0] * 100.0


METRICS = {
    "atr14": {
        "label": "ATR (14)",
        "hint": "% por candle",
        "description": "Average True Range de Wilder sobre 14 candles, como % do último preço.",
    },
    "rvol": {
        "label": "Vol. realizada",
        "hint": "anualizada",
        "description": "Desvio-padrão dos retornos logarítmicos, anualizado.",
    },
    "parkinson": {
        "label": "Parkinson",
        "hint": "anualizada",
        "description": "Estimador de máxima/mínima de Parkinson (1980), anualizado.",
    },
    "gk": {
        "label": "Garman-Klass",
        "hint": "anualizada",
        "description": "Estimador OHLC de Garman-Klass (1980), anualizado.",
    },
    "range": {
        "label": "Range da janela",
        "hint": "máx→mín",
        "description": "Amplitude total entre a máxima e a mínima da janela analisada.",
    },
}


def compute(metric: str, candles: Sequence[Candle], annualise: float) -> Optional[float]:
    if len(candles) < 2:
        return None
    if metric == "atr14":
        return atr_percent(candles, 14)
    if metric == "rvol":
        return realised_volatility(candles, annualise)
    if metric == "parkinson":
        return parkinson_volatility(candles, annualise)
    if metric == "gk":
        return garman_klass_volatility(candles, annualise)
    if metric == "range":
        return window_range_percent(candles)
    return atr_percent(candles, 14)


def percentile(values: Iterable[float], q: float) -> Optional[float]:
    ordered = sorted(v for v in values if v is not None and math.isfinite(v))
    if not ordered:
        return None
    if len(ordered) == 1:
        return ordered[0]
    pos = q * (len(ordered) - 1)
    low = int(math.floor(pos))
    high = min(low + 1, len(ordered) - 1)
    frac = pos - low
    return ordered[low] * (1.0 - frac) + ordered[high] * frac
