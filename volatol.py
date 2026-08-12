#!/usr/bin/env python3
"""VOLATOL — mapa de volatilidade ao vivo de cripto e forex.

Uso:
    python volatol.py                 sobe o painel e abre o navegador
    python volatol.py --port 9000     escolhe a porta
    python volatol.py --no-browser    não abre o navegador
    python volatol.py --check         testa as fontes públicas e sai

Só usa a biblioteca padrão do Python 3.9+. Nenhum pip install.
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
import webbrowser

if sys.version_info < (3, 9):
    raise SystemExit("VOLATOL precisa de Python 3.9 ou mais novo.")

# Legacy Windows consoles still run on a single-byte code page, and an accented
# character in a status line should never take the panel down.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass

sys.path.insert(0, __file__.rsplit("volatol.py", 1)[0] or ".")

from app import engine, server  # noqa: E402

BANNER = r"""
        __     __         _         _
        \ \   / /__  _ __| |_  __ _| |_  ___  _
         \ \ / / _ \| |  _| _ \/ _` | _ \/ _ \| |
          \ V / (_) | | | | | | (_| | | | (_) | |
           \_/ \___/|_| |_| |_|\__,_|_|_|\___/|_|
"""


def check() -> int:
    print(BANNER)
    print("Testando as fontes públicas...\n")
    failures = 0

    for market, candle, window in (("crypto", "1h", "24h"), ("forex", "1h", "24h")):
        started = time.time()
        label = market.upper().ljust(7)
        try:
            params = engine.resolve(market, candle, window, "atr14", "USD", 12, "weighted")
            snapshot = engine.build(params)
            elapsed = time.time() - started
            top = snapshot["assets"][0]
            print(f"  {label} ok   {len(snapshot['assets']):>2} ativos em {elapsed:5.2f}s "
                  f"· fonte {', '.join(snapshot['sources'])}")
            print(f"          topo: {top['symbol']} {top['volatility']:.2f}% "
                  f"· notional US$ {top['notionalUsd']:,.0f} "
                  f"({'medido' if top['measured'] else 'estimado'})")
        except Exception as exc:  # noqa: BLE001 - this is the diagnostic path
            failures += 1
            print(f"  {label} FALHOU  {exc}")

    print()
    if failures:
        print("Alguma fonte não respondeu. Verifique a rede, proxy ou bloqueio regional.")
    else:
        print("Tudo respondendo.")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="volatol", description="Mapa de volatilidade ao vivo.")
    parser.add_argument("--host", default="127.0.0.1", help="interface de escuta")
    parser.add_argument("--port", type=int, default=8756, help="porta inicial (usa a próxima livre)")
    parser.add_argument("--no-browser", action="store_true", help="não abrir o navegador")
    parser.add_argument("--verbose", action="store_true", help="log de requisições")
    parser.add_argument("--check", action="store_true", help="testar as fontes e sair")
    args = parser.parse_args()

    if args.check:
        return check()

    httpd, port = server.create(args.host, args.port, args.verbose)
    url = f"http://{args.host}:{port}/"

    print(BANNER)
    print(f"  painel ao vivo   {url}")
    print("  fontes           Binance / Bybit (cripto) · Yahoo Finance (forex)")
    print("  encerrar         Ctrl+C\n")

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n  encerrando…")
    finally:
        httpd.shutdown()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
