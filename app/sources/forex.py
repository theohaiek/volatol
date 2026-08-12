"""Forex and metals candles from the public Yahoo Finance chart endpoint.

Spot FX is an OTC market: there is no consolidated tape, so no public source
publishes traded volume per pair. Yahoo returns OHLC for every pair and a
volume field that is always zero. The notional estimate lives in
`app.notional`; this module only fetches prices and measures how alive each
pair actually was during the window.
"""

from __future__ import annotations

import concurrent.futures
import time
import urllib.parse
from typing import Dict, List, Optional, Sequence, Tuple

from .. import net
from ..models import Candle, Instrument

HOSTS = ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com")

# Yahoo has no 4h bucket, so it is folded from 60m candles.
INTERVALS = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "60m", "4h": "60m", "1d": "1d"}
FOLD = {"4h": 4}

# Yahoo caps how far back each granularity may reach.
MAX_LOOKBACK = {"1m": 7 * 86400, "5m": 58 * 86400, "15m": 58 * 86400,
                "60m": 700 * 86400, "1d": 20 * 365 * 86400}


class Pair:
    __slots__ = ("symbol", "yahoo", "name", "group", "kind", "multiplier")

    def __init__(self, symbol: str, yahoo: str, name: str, group: str,
                 kind: str = "fx", multiplier: float = 0.0) -> None:
        self.symbol = symbol
        self.yahoo = yahoo
        self.name = name
        self.group = group
        self.kind = kind
        self.multiplier = multiplier


PAIRS: Tuple[Pair, ...] = (
    Pair("EUR/USD", "EURUSD=X", "Euro / Dólar americano", "major"),
    Pair("USD/JPY", "JPY=X", "Dólar americano / Iene", "major"),
    Pair("GBP/USD", "GBPUSD=X", "Libra esterlina / Dólar", "major"),
    Pair("AUD/USD", "AUDUSD=X", "Dólar australiano / Dólar", "major"),
    Pair("USD/CAD", "CAD=X", "Dólar americano / Dólar canadense", "major"),
    Pair("USD/CHF", "CHF=X", "Dólar americano / Franco suíço", "major"),
    Pair("NZD/USD", "NZDUSD=X", "Dólar neozelandês / Dólar", "major"),

    Pair("EUR/JPY", "EURJPY=X", "Euro / Iene", "cross"),
    Pair("GBP/JPY", "GBPJPY=X", "Libra / Iene", "cross"),
    Pair("EUR/GBP", "EURGBP=X", "Euro / Libra", "cross"),
    Pair("EUR/CHF", "EURCHF=X", "Euro / Franco suíço", "cross"),
    Pair("AUD/JPY", "AUDJPY=X", "Dólar australiano / Iene", "cross"),
    Pair("CAD/JPY", "CADJPY=X", "Dólar canadense / Iene", "cross"),
    Pair("CHF/JPY", "CHFJPY=X", "Franco suíço / Iene", "cross"),
    Pair("EUR/AUD", "EURAUD=X", "Euro / Dólar australiano", "cross"),
    Pair("EUR/CAD", "EURCAD=X", "Euro / Dólar canadense", "cross"),
    Pair("GBP/AUD", "GBPAUD=X", "Libra / Dólar australiano", "cross"),
    Pair("GBP/CAD", "GBPCAD=X", "Libra / Dólar canadense", "cross"),
    Pair("GBP/CHF", "GBPCHF=X", "Libra / Franco suíço", "cross"),
    Pair("AUD/NZD", "AUDNZD=X", "Dólar australiano / Neozelandês", "cross"),
    Pair("AUD/CAD", "AUDCAD=X", "Dólar australiano / Canadense", "cross"),
    Pair("NZD/JPY", "NZDJPY=X", "Dólar neozelandês / Iene", "cross"),
    Pair("EUR/NZD", "EURNZD=X", "Euro / Dólar neozelandês", "cross"),

    Pair("USD/MXN", "MXN=X", "Dólar / Peso mexicano", "em"),
    Pair("USD/BRL", "BRL=X", "Dólar / Real brasileiro", "em"),
    Pair("USD/ZAR", "ZAR=X", "Dólar / Rand sul-africano", "em"),
    Pair("USD/TRY", "TRY=X", "Dólar / Lira turca", "em"),
    Pair("USD/CNY", "CNY=X", "Dólar / Yuan", "em"),
    Pair("USD/INR", "INR=X", "Dólar / Rupia indiana", "em"),
    Pair("USD/SGD", "SGD=X", "Dólar / Dólar de Singapura", "em"),
    Pair("USD/HKD", "HKD=X", "Dólar / Dólar de Hong Kong", "em"),
    Pair("USD/KRW", "KRW=X", "Dólar / Won sul-coreano", "em"),
    Pair("USD/TWD", "TWD=X", "Dólar / Novo dólar taiwanês", "em"),
    Pair("USD/SEK", "SEK=X", "Dólar / Coroa sueca", "em"),
    Pair("USD/NOK", "NOK=X", "Dólar / Coroa norueguesa", "em"),
    Pair("USD/PLN", "PLN=X", "Dólar / Zloty polonês", "em"),

    # COMEX futures do publish real traded volume, so these two are measured.
    # Contract sizes are the COMEX specification: GC = 100 troy oz, SI = 5000.
    Pair("XAU/USD", "GC=F", "Ouro (futuro COMEX GC)", "metal", kind="future", multiplier=100.0),
    Pair("XAG/USD", "SI=F", "Prata (futuro COMEX SI)", "metal", kind="future", multiplier=5000.0),
)

PAIRS_BY_SYMBOL = {p.symbol: p for p in PAIRS}


def _chart_url(host: str, symbol: str, interval: str, span: int) -> str:
    now = int(time.time())
    span = min(span, MAX_LOOKBACK.get(interval, 700 * 86400))
    quoted = urllib.parse.quote(symbol, safe="")
    return (f"{host}/v8/finance/chart/{quoted}"
            f"?period1={now - span}&period2={now}&interval={interval}"
            f"&includePrePost=false&events=div%2Csplit")


def _parse_chart(payload: object) -> List[Candle]:
    chart = (payload or {}).get("chart") or {}
    results = chart.get("result") or []
    if not results:
        raise RuntimeError(str(chart.get("error") or "resposta vazia do Yahoo"))

    result = results[0]
    stamps = result.get("timestamp") or []
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]

    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []

    candles: List[Candle] = []
    for i, stamp in enumerate(stamps):
        try:
            o = opens[i]; h = highs[i]; l = lows[i]; c = closes[i]
        except IndexError:
            continue
        if c is None:
            continue
        o = o if o is not None else c
        h = h if h is not None else max(o, c)
        l = l if l is not None else min(o, c)
        volume = 0.0
        if i < len(volumes) and volumes[i]:
            volume = float(volumes[i])
        candles.append(Candle(
            open_time=int(stamp) * 1000,
            open=float(o), high=float(h), low=float(l), close=float(c),
            volume=volume,
        ))
    return candles


def _fold(candles: Sequence[Candle], factor: int) -> List[Candle]:
    if factor <= 1 or not candles:
        return list(candles)

    bucket_ms = 3600_000 * factor
    folded: List[Candle] = []
    current: Optional[Candle] = None
    current_key: Optional[int] = None

    for candle in candles:
        key = candle.open_time // bucket_ms
        if current is None or key != current_key:
            if current is not None:
                folded.append(current)
            current = Candle(
                open_time=key * bucket_ms,
                open=candle.open, high=candle.high, low=candle.low, close=candle.close,
                volume=candle.volume,
            )
            current_key = key
        else:
            current.high = max(current.high, candle.high)
            current.low = min(current.low, candle.low)
            current.close = candle.close
            current.volume += candle.volume
    if current is not None:
        folded.append(current)
    return folded


def fetch_candles(pair: Pair, timeframe: str, span_seconds: int) -> List[Candle]:
    interval = INTERVALS.get(timeframe, "60m")
    errors: List[str] = []
    for host in HOSTS:
        try:
            payload = net.get_json(_chart_url(host, pair.yahoo, interval, span_seconds),
                                   timeout=15.0, retries=1)
            candles = _parse_chart(payload)
            return _fold(candles, FOLD.get(timeframe, 1))
        except Exception as exc:  # noqa: BLE001 - try the mirror
            errors.append(str(exc))
    raise RuntimeError(f"Yahoo falhou para {pair.yahoo}: {'; '.join(errors[-2:])}")


def load(timeframe: str, span_seconds: int, symbols: Optional[Sequence[str]] = None,
         workers: int = 10) -> Tuple[List[Instrument], List[str]]:
    wanted = [PAIRS_BY_SYMBOL[s] for s in symbols if s in PAIRS_BY_SYMBOL] if symbols else list(PAIRS)
    warnings: List[str] = []

    def fetch(pair: Pair) -> Optional[Instrument]:
        try:
            candles = fetch_candles(pair, timeframe, span_seconds)
        except Exception:
            return None
        if len(candles) < 3:
            return None

        measured = pair.kind == "future" and pair.multiplier > 0
        notional = 0.0
        if measured:
            for candle in candles:
                notional += candle.volume * candle.close * pair.multiplier
                candle.quote_volume = candle.volume * candle.close * pair.multiplier

        return Instrument(
            identifier=f"forex:{pair.symbol}",
            symbol=pair.symbol,
            name=pair.name,
            pair=pair.yahoo,
            market="forex",
            source="Yahoo Finance",
            price=candles[-1].close,
            quote_volume_24h=notional,
            candles=candles,
            measured_volume=measured,
            notional_note=(
                "Volume de contratos negociados na COMEX, convertido em USD pelo tamanho do contrato."
                if measured else ""
            ),
            meta={"group": pair.group, "kind": pair.kind},
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(fetch, wanted))

    instruments = [item for item in results if item is not None]
    missing = len(wanted) - len(instruments)
    if missing:
        warnings.append(f"{missing} pares sem resposta da fonte")
    if not instruments:
        raise RuntimeError("Yahoo Finance não respondeu para nenhum par de forex")
    return instruments, warnings


_RATE_SYMBOLS = {"EUR": "EURUSD=X", "GBP": "GBPUSD=X", "BRL": "BRL=X", "JPY": "JPY=X"}
_RATE_INVERTED = {"EUR": False, "GBP": False, "BRL": True, "JPY": True}


def usd_conversion_rates() -> Dict[str, float]:
    """How many units of each currency one USD buys."""
    rates: Dict[str, float] = {"USD": 1.0}

    def fetch(item: Tuple[str, str]) -> Tuple[str, Optional[float]]:
        code, symbol = item
        for host in HOSTS:
            try:
                payload = net.get_json(_chart_url(host, symbol, "1d", 5 * 86400), timeout=10.0, retries=0)
                price = (((payload.get("chart") or {}).get("result") or [{}])[0]
                         .get("meta", {}).get("regularMarketPrice"))
                if price:
                    value = float(price)
                    return code, (value if _RATE_INVERTED[code] else 1.0 / value)
            except Exception:  # noqa: BLE001
                continue
        return code, None

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for code, value in pool.map(fetch, _RATE_SYMBOLS.items()):
            if value and value > 0:
                rates[code] = value
    return rates
