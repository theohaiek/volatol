"""Shared value objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass(slots=True)
class Candle:
    open_time: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    quote_volume: float = 0.0
    trades: int = 0


@dataclass(slots=True)
class Instrument:
    """One tradable thing that can become a bubble."""

    identifier: str
    symbol: str
    name: str
    pair: str
    market: str
    source: str
    price: float = 0.0
    quote_volume_24h: float = 0.0
    candles: List[Candle] = field(default_factory=list)
    measured_volume: bool = True
    notional_note: str = ""
    meta: Dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class MarketData:
    instruments: List[Instrument]
    sources: List[str]
    notional_basis: str
    notice: str
    session_seconds_per_year: float
    stale: bool = False
    warnings: List[str] = field(default_factory=list)
    price_usd: Optional[Dict[str, float]] = None
