"""Crypto spot data from public exchange endpoints.

Binance is primary; Bybit and OKX are drop-in fallbacks so the panel survives a
regional block or an outage on any single venue. Volume here is genuinely
measured: exchanges publish the quote-currency turnover of every candle.
"""

from __future__ import annotations

import concurrent.futures
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .. import net
from ..models import Candle, Instrument

BINANCE_HOSTS = (
    "https://api.binance.com",
    "https://api-gcp.binance.com",
    "https://api1.binance.com",
    "https://api2.binance.com",
    "https://data-api.binance.vision",
)

# Longest first so USDC is not mistaken for USD when stripping a suffix.
USD_QUOTES = ("FDUSD", "USDC", "USDT", "TUSD", "BUSD", "USDP", "DAI", "USD")

STABLECOINS = {
    "USD", "USDT", "USDC", "BUSD", "FDUSD", "TUSD", "DAI", "USDP", "USDD", "PYUSD",
    "EURI", "EUR", "GBP", "AUD", "TRY", "BRL", "ARS", "ZAR", "PLN", "RON",
    "CZK", "MXN", "COP", "JPY", "NGN", "UAH", "IDRT", "BIDR", "VAI", "SUSD",
    "USDS", "USD1", "RLUSD", "FRAX", "LUSD", "GUSD", "USTC", "AEUR", "XUSD",
}

LEVERAGED_SUFFIXES = ("UP", "DOWN", "BULL", "BEAR", "3L", "3S", "5L", "5S")

INTERVALS = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d"}

NAMES = {
    "BTC": "Bitcoin", "ETH": "Ethereum", "BNB": "BNB", "SOL": "Solana",
    "XRP": "XRP", "DOGE": "Dogecoin", "ADA": "Cardano", "TRX": "TRON",
    "AVAX": "Avalanche", "LINK": "Chainlink", "DOT": "Polkadot", "MATIC": "Polygon",
    "POL": "Polygon", "SHIB": "Shiba Inu", "LTC": "Litecoin", "BCH": "Bitcoin Cash",
    "UNI": "Uniswap", "ATOM": "Cosmos", "XLM": "Stellar", "ETC": "Ethereum Classic",
    "FIL": "Filecoin", "ICP": "Internet Computer", "APT": "Aptos", "ARB": "Arbitrum",
    "OP": "Optimism", "NEAR": "NEAR Protocol", "INJ": "Injective", "SUI": "Sui",
    "SEI": "Sei", "TIA": "Celestia", "AAVE": "Aave", "MKR": "Maker",
    "RUNE": "THORChain", "ALGO": "Algorand", "VET": "VeChain", "HBAR": "Hedera",
    "IMX": "Immutable", "GRT": "The Graph", "SAND": "The Sandbox", "MANA": "Decentraland",
    "AXS": "Axie Infinity", "FTM": "Fantom", "EGLD": "MultiversX", "THETA": "Theta",
    "FLOW": "Flow", "CHZ": "Chiliz", "CRV": "Curve DAO", "LDO": "Lido DAO",
    "SNX": "Synthetix", "COMP": "Compound", "ENS": "Ethereum Name Service",
    "PEPE": "Pepe", "WIF": "dogwifhat", "BONK": "Bonk", "FLOKI": "Floki",
    "JUP": "Jupiter", "PYTH": "Pyth Network", "STRK": "Starknet", "WLD": "Worldcoin",
    "ORDI": "ORDI", "RNDR": "Render", "RENDER": "Render", "FET": "Artificial Superintelligence",
    "TON": "Toncoin", "KAS": "Kaspa", "STX": "Stacks", "STRAX": "Stratis",
    "QNT": "Quant", "STORJ": "Storj", "ZEC": "Zcash", "DASH": "Dash",
    "XMR": "Monero", "EOS": "EOS", "NEO": "Neo", "IOTA": "IOTA",
    "GALA": "Gala", "APE": "ApeCoin", "CAKE": "PancakeSwap", "DYDX": "dYdX",
    "BLUR": "Blur", "MEME": "Memecoin", "ENA": "Ethena", "W": "Wormhole",
    "TAO": "Bittensor", "ONDO": "Ondo", "S": "Sonic", "HYPE": "Hyperliquid",
}


def _split_symbol(symbol: str) -> Optional[Tuple[str, str]]:
    for quote in USD_QUOTES:
        if symbol.endswith(quote) and len(symbol) > len(quote):
            return symbol[: -len(quote)], quote
    return None


def _is_tradeable_base(base: str) -> bool:
    if base in STABLECOINS or len(base) < 2:
        return False
    for suffix in LEVERAGED_SUFFIXES:
        if base.endswith(suffix) and len(base) > len(suffix) + 1:
            return False
    return True


def _try_hosts(paths: Sequence[str], parse: Callable[[object], object], timeout: float = 12.0):
    errors: List[str] = []
    for host in BINANCE_HOSTS:
        for path in paths:
            try:
                return parse(net.get_json(host + path, timeout=timeout, retries=1)), host
            except Exception as exc:  # noqa: BLE001 - fall through to the next mirror
                errors.append(f"{host}: {exc}")
                break
    raise RuntimeError("Binance indisponível — " + " | ".join(errors[-3:]))


class BinanceSource:
    name = "Binance"

    def rank(self, limit: int) -> List[Dict[str, object]]:
        """Top base assets by aggregated USD-quoted turnover in the last 24h."""

        def parse(payload):
            if not isinstance(payload, list):
                raise RuntimeError("payload inesperado")
            return payload

        tickers, host = _try_hosts(("/api/v3/ticker/24hr",), parse, timeout=25.0)

        best: Dict[str, Dict[str, object]] = {}
        for row in tickers:
            symbol = row.get("symbol", "")
            split = _split_symbol(symbol)
            if not split:
                continue
            base, quote = split
            if not _is_tradeable_base(base):
                continue
            try:
                turnover = float(row.get("quoteVolume") or 0.0)
                price = float(row.get("lastPrice") or 0.0)
                count = int(row.get("count") or 0)
            except (TypeError, ValueError):
                continue
            if turnover <= 0 or price <= 0 or count <= 0:
                continue

            entry = best.get(base)
            if entry is None:
                entry = {"base": base, "turnover": 0.0, "symbol": symbol, "price": price,
                         "best": 0.0, "quote": quote, "host": host}
                best[base] = entry
            entry["turnover"] = float(entry["turnover"]) + turnover
            if turnover > float(entry["best"]):
                entry["best"] = turnover
                entry["symbol"] = symbol
                entry["price"] = price
                entry["quote"] = quote

        ordered = sorted(best.values(), key=lambda e: float(e["turnover"]), reverse=True)
        return ordered[: max(limit, 1)]

    def klines(self, symbol: str, interval: str, limit: int, host: str) -> List[Candle]:
        path = f"/api/v3/klines?symbol={symbol}&interval={interval}&limit={min(max(limit, 2), 1000)}"
        rows = net.get_json(host + path, timeout=15.0, retries=1)
        candles: List[Candle] = []
        for row in rows:
            try:
                candles.append(Candle(
                    open_time=int(row[0]),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[5]),
                    quote_volume=float(row[7]),
                    trades=int(row[8]),
                ))
            except (IndexError, TypeError, ValueError):
                continue
        return candles


class BybitSource:
    name = "Bybit"
    HOST = "https://api.bybit.com"
    INTERVALS = {"1m": "1", "5m": "5", "15m": "15", "1h": "60", "4h": "240", "1d": "D"}

    def rank(self, limit: int) -> List[Dict[str, object]]:
        payload = net.get_json(self.HOST + "/v5/market/tickers?category=spot", timeout=20.0, retries=1)
        rows = (payload.get("result") or {}).get("list") or []
        best: Dict[str, Dict[str, object]] = {}
        for row in rows:
            symbol = row.get("symbol", "")
            split = _split_symbol(symbol)
            if not split:
                continue
            base, quote = split
            if not _is_tradeable_base(base):
                continue
            try:
                turnover = float(row.get("turnover24h") or 0.0)
                price = float(row.get("lastPrice") or 0.0)
            except (TypeError, ValueError):
                continue
            if turnover <= 0 or price <= 0:
                continue
            entry = best.get(base)
            if entry is None:
                entry = {"base": base, "turnover": 0.0, "symbol": symbol, "price": price,
                         "best": 0.0, "quote": quote, "host": self.HOST}
                best[base] = entry
            entry["turnover"] = float(entry["turnover"]) + turnover
            if turnover > float(entry["best"]):
                entry.update({"best": turnover, "symbol": symbol, "price": price, "quote": quote})
        ordered = sorted(best.values(), key=lambda e: float(e["turnover"]), reverse=True)
        return ordered[: max(limit, 1)]

    def klines(self, symbol: str, interval: str, limit: int, host: str) -> List[Candle]:
        mapped = self.INTERVALS.get(interval, "60")
        url = (f"{self.HOST}/v5/market/kline?category=spot&symbol={symbol}"
               f"&interval={mapped}&limit={min(max(limit, 2), 1000)}")
        payload = net.get_json(url, timeout=15.0, retries=1)
        rows = (payload.get("result") or {}).get("list") or []
        candles: List[Candle] = []
        for row in reversed(rows):
            try:
                candles.append(Candle(
                    open_time=int(row[0]),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[5]),
                    quote_volume=float(row[6]),
                ))
            except (IndexError, TypeError, ValueError):
                continue
        return candles


SOURCES = (BinanceSource(), BybitSource())


def load(interval: str, candle_count: int, limit: int, workers: int = 12) -> Tuple[List[Instrument], str]:
    """Fetch the top `limit` assets with `candle_count` candles each."""
    mapped = INTERVALS.get(interval, "1h")
    last_error: Optional[Exception] = None

    for source in SOURCES:
        try:
            ranked = source.rank(limit)
        except Exception as exc:  # noqa: BLE001 - try the next venue
            last_error = exc
            continue

        if not ranked:
            last_error = RuntimeError(f"{source.name} não retornou ativos")
            continue

        def fetch(entry: Dict[str, object]) -> Optional[Instrument]:
            symbol = str(entry["symbol"])
            try:
                candles = source.klines(symbol, mapped, candle_count, str(entry.get("host") or ""))
            except Exception:
                return None
            if len(candles) < 3:
                return None
            base = str(entry["base"])
            return Instrument(
                identifier=f"crypto:{base}",
                symbol=base,
                name=NAMES.get(base, base),
                pair=symbol,
                market="crypto",
                source=source.name,
                price=candles[-1].close,
                quote_volume_24h=float(entry["turnover"]),
                candles=candles,
                measured_volume=True,
                notional_note="Volume negociado medido em exchange, somado sobre a janela.",
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(fetch, ranked))

        instruments = [item for item in results if item is not None]
        if len(instruments) >= max(3, len(ranked) // 3):
            return instruments, source.name
        last_error = RuntimeError(f"{source.name} devolveu poucos candles")

    raise RuntimeError(f"Nenhuma fonte de cripto respondeu: {last_error}")
