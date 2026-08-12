"""Builds the snapshot the panel renders: one entry per bubble."""

from __future__ import annotations

import math
import time
from typing import Any, Dict, List, Optional, Sequence

from . import notional as notional_model
from . import volatility
from .cache import TTLCache
from .models import Candle, Instrument
from .sources import crypto as crypto_source
from .sources import forex as forex_source

SECONDS_PER_YEAR = 365.0 * 24 * 3600
FX_SESSION_SECONDS_PER_YEAR = 262.0 * 24 * 3600

CANDLES = {
    "1m": {"label": "1M", "seconds": 60, "windows": ["1h", "4h", "12h"]},
    "5m": {"label": "5M", "seconds": 300, "windows": ["4h", "12h", "24h", "3d"]},
    "15m": {"label": "15M", "seconds": 900, "windows": ["12h", "24h", "3d", "7d"]},
    "1h": {"label": "1H", "seconds": 3600, "windows": ["24h", "3d", "7d", "30d"]},
    "4h": {"label": "4H", "seconds": 14400, "windows": ["7d", "30d", "90d"]},
    "1d": {"label": "1D", "seconds": 86400, "windows": ["30d", "90d", "180d", "365d"]},
}

WINDOWS = {
    "1h": {"label": "1H", "seconds": 3600},
    "4h": {"label": "4H", "seconds": 4 * 3600},
    "12h": {"label": "12H", "seconds": 12 * 3600},
    "24h": {"label": "24H", "seconds": 24 * 3600},
    "3d": {"label": "3D", "seconds": 3 * 86400},
    "7d": {"label": "7D", "seconds": 7 * 86400},
    "30d": {"label": "30D", "seconds": 30 * 86400},
    "90d": {"label": "90D", "seconds": 90 * 86400},
    "180d": {"label": "180D", "seconds": 180 * 86400},
    "365d": {"label": "365D", "seconds": 365 * 86400},
}

QUOTES = {
    "USD": {"label": "USD"},
    "EUR": {"label": "EUR"},
    "BRL": {"label": "BRL"},
    "GBP": {"label": "GBP"},
    "JPY": {"label": "JPY"},
}

MARKETS = {
    "crypto": {
        "label": "CRYPTO",
        "note": "Cripto usa volume realmente negociado em exchange, somado sobre a janela.",
    },
    "forex": {
        "label": "FOREX",
        "note": ("Forex é OTC e não tem volume público consolidado. O notional é estimado a "
                 "partir do giro publicado pelo BIS, modulado pelo perfil horário de sessão e "
                 "pela atividade medida nos candles."),
    },
}

# Bubble area is volatility weighted by the USD notional behind it:
#
#     score = notional ** NOTIONAL_EXPONENT * volatility ** VOLATILITY_EXPONENT
#
# Both live in log space because notional spans four orders of magnitude while
# volatility spans one or two. The exponents are set so that a thin microcap
# printing 12% cannot outrank a major moving 0.3% on a thousand times the
# money — that is exactly the illiquid noise this panel exists to suppress —
# while a genuinely volatile liquid asset still climbs to the top.
NOTIONAL_EXPONENT = 0.75
VOLATILITY_EXPONENT = 0.45

# Colour reads as a heat scale, so it blends the log-normalised value with the
# rank. Pure value would collapse the whole field into one hue whenever a
# single asset melts up; pure rank would stop meaning anything at all.
HEAT_VALUE_WEIGHT = 0.65

_cache = TTLCache(default_ttl=30.0, stale_grace=1800.0)


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def resolve(market: str, candle: str, window: str, metric: str, quote: str,
            limit: int, sizing: str) -> Dict[str, Any]:
    market = market if market in MARKETS else "crypto"
    candle = candle if candle in CANDLES else "1h"
    allowed = CANDLES[candle]["windows"]
    window = window if window in allowed else allowed[0]
    metric = metric if metric in volatility.METRICS else "atr14"
    quote = quote if quote in QUOTES else "USD"
    limit = int(_clamp(limit, 6, 60))
    sizing = sizing if sizing in ("weighted", "volatility") else "weighted"
    return {"market": market, "candle": candle, "window": window, "metric": metric,
            "quote": quote, "limit": limit, "sizing": sizing}


def _candle_count(candle: str, window: str) -> int:
    seconds = CANDLES[candle]["seconds"]
    span = WINDOWS[window]["seconds"]
    return int(_clamp(math.ceil(span / seconds), 4, 1000))


# The pool is always fetched at full size and sliced per request, so moving the
# "assets on the map" slider never triggers a refetch.
POOL_SIZE = 60


def _load_market(market: str, candle: str, window: str):
    count = _candle_count(candle, window)
    if market == "crypto":
        instruments, source = crypto_source.load(candle, count, POOL_SIZE)
        return {"instruments": instruments, "sources": [source], "warnings": []}
    span = WINDOWS[window]["seconds"]
    instruments, warnings = forex_source.load(candle, int(span * 1.6) + 4 * 86400)
    return {"instruments": instruments, "sources": ["Yahoo Finance"], "warnings": warnings}


def _load_rates() -> Dict[str, float]:
    rates, _ = _cache.get_or_load("fx-rates", forex_source.usd_conversion_rates, ttl=600.0)
    return rates


def _trim(candles: Sequence[Candle], count: int) -> List[Candle]:
    if len(candles) <= count:
        return list(candles)
    return list(candles[-count:])


def _spark(candles: Sequence[Candle], points: int = 48) -> List[float]:
    closes = [c.close for c in candles if c.close > 0]
    if len(closes) <= points:
        return [round(v, 8) for v in closes]
    step = len(closes) / points
    return [round(closes[int(i * step)], 8) for i in range(points)]


def build(params: Dict[str, Any]) -> Dict[str, Any]:
    market = params["market"]
    candle = params["candle"]
    window = params["window"]
    metric = params["metric"]
    quote = params["quote"]
    limit = params["limit"]

    count = _candle_count(candle, window)
    candle_seconds = CANDLES[candle]["seconds"]
    session_seconds = SECONDS_PER_YEAR if market == "crypto" else FX_SESSION_SECONDS_PER_YEAR
    annualise = volatility.annualisation(candle_seconds, session_seconds)

    ttl = _clamp(candle_seconds / 4.0, 15.0, 120.0)
    key = f"{market}:{candle}:{window}"
    payload, stale = _cache.get_or_load(key, lambda: _load_market(market, candle, window), ttl=ttl)

    instruments: List[Instrument] = payload["instruments"]
    sources: List[str] = list(payload["sources"])
    warnings: List[str] = list(payload["warnings"])

    rows: List[Dict[str, Any]] = []
    any_estimated = False
    any_measured = False
    market_open = True

    for instrument in instruments:
        candles = _trim(instrument.candles, count)
        if len(candles) < 4:
            continue

        value = volatility.compute(metric, candles, annualise)
        if value is None or not math.isfinite(value) or value <= 0:
            continue

        highs = [c.high for c in candles if c.high > 0]
        lows = [c.low for c in candles if c.low > 0]
        if not highs or not lows:
            continue

        if instrument.market == "crypto" or instrument.measured_volume:
            usd_notional = sum(c.quote_volume for c in candles)
            measured = True
            note = instrument.notional_note
            basis = "measured"
        else:
            estimate = notional_model.estimate(instrument.symbol, candles,
                                               WINDOWS[window]["seconds"])
            usd_notional = float(estimate["notional"])
            measured = False
            note = str(estimate["note"])
            basis = str(estimate["basis"])
            if basis == "none":
                continue
            market_open = market_open and bool(estimate["open"])

        any_measured = any_measured or measured
        any_estimated = any_estimated or not measured

        rows.append({
            "id": instrument.identifier,
            "symbol": instrument.symbol,
            "name": instrument.name,
            "pair": instrument.pair,
            "volatility": round(value, 4),
            "notionalUsd": usd_notional,
            "price": instrument.price,
            "change": volatility.close_to_close_move(candles) or 0.0,
            "rangePct": volatility.window_range_percent(candles) or 0.0,
            "high": max(highs),
            "low": min(lows),
            "candles": len(candles),
            "measured": measured,
            "note": note,
            "basis": basis,
            "source": instrument.source,
            "spark": _spark(candles),
        })

    if not rows:
        raise RuntimeError("Nenhum ativo com dados suficientes para a janela escolhida.")

    values = sorted(row["volatility"] for row in rows)
    lo_log = math.log(max(values[0], 1e-9))
    hi_log = math.log(max(values[-1], 1e-9))
    log_span = hi_log - lo_log
    last_rank = max(len(values) - 1, 1)

    raw_scores = [
        (max(row["notionalUsd"], 1.0) ** NOTIONAL_EXPONENT)
        * (max(row["volatility"], 1e-6) ** VOLATILITY_EXPONENT)
        for row in rows
    ]
    max_raw = max(raw_scores) or 1.0
    max_vol = values[-1] or 1.0

    for row, raw in zip(rows, raw_scores):
        row["score"] = round(raw / max_raw, 6)
        row["volScore"] = round((row["volatility"] / max_vol) ** 0.7, 6)

        if log_span <= 0:
            heat = 0.5
        else:
            by_value = (math.log(max(row["volatility"], 1e-9)) - lo_log) / log_span
            by_rank = values.index(row["volatility"]) / last_rank
            heat = HEAT_VALUE_WEIGHT * by_value + (1.0 - HEAT_VALUE_WEIGHT) * by_rank
        row["heat"] = round(_clamp(heat, 0.0, 1.0), 4)

    sort_key = "score" if params["sizing"] == "weighted" else "volScore"
    rows.sort(key=lambda r: r[sort_key], reverse=True)
    rows = rows[:limit]

    rate = 1.0
    if quote != "USD":
        rate = _load_rates().get(quote, 1.0)
    for row in rows:
        row["notional"] = row["notionalUsd"] * rate

    if any_measured and not any_estimated:
        notional_basis = "measured"
        notice = "volume medido em exchange"
    elif any_estimated and not any_measured:
        notional_basis = "estimated"
        notice = "notional estimado (BIS + perfil de sessão)"
    else:
        notional_basis = "mixed"
        notice = "volume medido em metais, estimado em FX"

    if market == "forex" and not market_open:
        warnings.append("Mercado de câmbio fechado — volatilidade calculada sobre o último pregão.")
        notice = "mercado fechado · " + notice

    return {
        "market": market,
        "candle": candle,
        "candleLabel": CANDLES[candle]["label"],
        "window": window,
        "windowLabel": WINDOWS[window]["label"],
        "metric": metric,
        "metricLabel": volatility.METRICS[metric]["label"],
        "quote": quote,
        "sizing": params["sizing"],
        "generatedAt": int(time.time()),
        "sources": sources,
        "notionalBasis": notional_basis,
        "notice": notice,
        "marketOpen": market_open,
        "warnings": warnings,
        "stale": stale,
        "assets": rows,
    }


def config() -> Dict[str, Any]:
    return {
        "markets": [{"id": k, "label": v["label"], "note": v["note"]} for k, v in MARKETS.items()],
        "candles": [{"id": k, "label": v["label"], "seconds": v["seconds"], "windows": v["windows"]}
                    for k, v in CANDLES.items()],
        "windows": [{"id": k, "label": v["label"], "seconds": v["seconds"]} for k, v in WINDOWS.items()],
        "metrics": [{"id": k, "label": v["label"], "hint": v["hint"], "description": v["description"]}
                    for k, v in volatility.METRICS.items()],
        "quotes": [{"id": k, "label": v["label"]} for k, v in QUOTES.items()],
        "defaults": {"market": "crypto", "candle": "1h", "window": "24h",
                     "metric": "atr14", "quote": "USD", "limit": 28, "sizing": "weighted"},
    }
