# VOLATOL

Mapa de volatilidade ao vivo de **cripto** e **forex**. Cada bolha é um ativo:
o **tamanho** é a volatilidade ponderada pelo notional em USD que o ativo está
movimentando, e a **cor** é a intensidade da volatilidade.

![VOLATOL](app/web/preview.jpg)

Só fontes de dados públicas, sem chave de API e sem cadastro. Backend em Python
puro da biblioteca padrão — **nenhum `pip install`**.

```bash
python volatol.py
```

O painel sobe em `http://127.0.0.1:8756/` e abre no navegador.

---

## Índice

- [Como rodar](#como-rodar)
- [O que o painel mostra](#o-que-o-painel-mostra)
- [Métricas de volatilidade](#métricas-de-volatilidade)
- [Como o tamanho da bolha é calculado](#como-o-tamanho-da-bolha-é-calculado)
- [Fontes de dados](#fontes-de-dados)
- [Volume em forex: o problema e o que fizemos](#volume-em-forex-o-problema-e-o-que-fizemos)
- [Estrutura](#estrutura)
- [Limitações conhecidas](#limitações-conhecidas)

---

## Como rodar

Requisito único: **Python 3.9 ou mais novo**.

```bash
python volatol.py                 # sobe o painel e abre o navegador
python volatol.py --port 9000     # escolhe a porta (usa a próxima livre se ocupada)
python volatol.py --no-browser    # não abre o navegador
python volatol.py --verbose       # log de requisições
python volatol.py --check         # testa as fontes públicas e sai
```

`--check` é o diagnóstico rápido: bate nas fontes, mede o tempo de resposta e
mostra o ativo mais volátil de cada mercado.

```
  CRYPTO  ok   12 ativos em  1.19s · fonte Binance
          topo: BTC 0.31% · notional US$ 811.394.726 (medido)
  FOREX   ok   12 ativos em  1.03s · fonte Yahoo Finance
          topo: EUR/USD 0.04% · notional US$ 1.948.579.166.667 (estimado)
```

## O que o painel mostra

| Controle | O que faz |
| --- | --- |
| **MERCADO** | Alterna entre cripto (Binance/Bybit) e forex + metais (Yahoo Finance). |
| **TIMEFRAME (CÁLCULO)** | Tamanho do candle usado no cálculo: 1m, 5m, 15m, 1h, 4h, 1d. |
| **TIMEFRAME (ANÁLISE)** | Janela analisada: de 1h a 365d. As opções se ajustam ao candle escolhido. |
| **MÉTRICA** | ATR(14), volatilidade realizada, Parkinson, Garman-Klass ou range da janela. |
| **MOEDA** | Moeda de exibição do notional (USD, EUR, BRL, GBP, JPY). O preço do ativo permanece na cotação nativa do par. |
| **⚙ Ajustes** | Quantidade de ativos, intervalo de atualização, base do tamanho da bolha, rótulos e movimento. |

Clicar numa bolha abre o painel de detalhe: sparkline da janela, preço,
variação, volume/notional, range, máxima, mínima, número de candles e a origem
do dado — com uma etiqueta explícita de **VOLUME MEDIDO** ou **NOTIONAL
ESTIMADO**.

## Métricas de volatilidade

Sendo `H`, `L`, `O`, `C` a máxima, mínima, abertura e fechamento de cada candle
da janela, e `N` o número de candles:

| Métrica | Fórmula | Unidade |
| --- | --- | --- |
| **ATR (14)** | Média móvel de Wilder do True Range sobre 14 candles, dividida pelo último fechamento. `TR = max(H−L, \|H−C₋₁\|, \|L−C₋₁\|)` | % por candle |
| **Vol. realizada** | `σ(ln(Cₜ/Cₜ₋₁)) × √(candles por ano)` | % anualizada |
| **Parkinson** | `√( Σ ln(H/L)² / (4·ln2·N) ) × √(candles por ano)` | % anualizada |
| **Garman-Klass** | `√( mean( ½·ln(H/L)² − (2ln2−1)·ln(C/O)² ) ) × √(candles por ano)` | % anualizada |
| **Range da janela** | `(max(H) − min(L)) / min(L)` | % total |

A anualização usa 365 dias para cripto (mercado 24/7) e 262 dias-sessão para
forex, que fecha da sexta 21:00 UTC ao domingo 21:00 UTC.

## Como o tamanho da bolha é calculado

A área da bolha representa **volatilidade ponderada por notional**:

```
score = notional_usd ** 0.75 × volatilidade ** 0.45
raio  ∝ √(score / max(score))
```

Os dois expoentes vivem em escala logarítmica porque o notional varia em quatro
ordens de grandeza enquanto a volatilidade varia em uma ou duas. Eles foram
escolhidos para que **um microcap fino imprimindo 12% não supere um ativo
líquido movendo 0,3% sobre mil vezes mais dinheiro** — esse ruído ilíquido é
exatamente o que o painel existe para filtrar. Um ativo genuinamente volátil
*e* líquido continua subindo ao topo.

Nos Ajustes é possível trocar a base do tamanho para **só volatilidade**, que
ignora o notional.

A **cor** é uma escala de calor independente do tamanho, interpolada em OkLCh
(azul-esverdeado → ciano → azul → violeta → magenta → âmbar), misturando o
valor log-normalizado com o ranking para que o campo não colapse numa única
tonalidade quando um único ativo dispara.

A área total das bolhas é normalizada para ocupar uma fração fixa do palco, e
o arranjo vem de uma simulação de forças própria (gravidade proporcional ao
score + resolução posicional de colisão), sem nenhuma biblioteca externa.

## Fontes de dados

Todas públicas, sem chave e sem cadastro.

### Cripto — volume **medido**

| Papel | Fonte |
| --- | --- |
| Universo e ranking | `GET api.binance.com/api/v3/ticker/24hr` |
| Candles OHLCV | `GET api.binance.com/api/v3/klines` |
| Fallback | Bybit `api.bybit.com/v5/market/{tickers,kline}` |
| Espelhos Binance | `api-gcp`, `api1`, `api2`, `data-api.binance.vision` |

Exchanges publicam o turnover em moeda de cotação de cada candle, então o
notional de cripto é **medido diretamente**, não estimado. Os pares de um mesmo
ativo contra USDT/USDC/FDUSD/BUSD/USD são agregados numa única bolha (BTCUSDT +
BTCUSDC + BTCFDUSD → uma bolha "BTC"), stablecoins são excluídas como ativo-base
e tokens alavancados (sufixos `UP`, `DOWN`, `BULL`, `BEAR`) são filtrados.

### Forex e metais — preço medido, notional estimado

| Papel | Fonte |
| --- | --- |
| Candles OHLC | `GET query1.finance.yahoo.com/v8/finance/chart/{símbolo}` (espelho em `query2`) |
| Giro por par | BIS Triennial Central Bank Survey 2025, Tabela 5 |
| Volume de metais | Yahoo, contratos futuros COMEX `GC=F` e `SI=F` |

Ouro e prata entram pelo futuro da COMEX, que **publica volume negociado real** —
essas duas bolhas são dimensionadas por volume medido, convertido em USD pelo
tamanho do contrato (GC = 100 onças troy, SI = 5.000).

## Volume em forex: o problema e o que fizemos

**Câmbio à vista é OTC.** Não existe tape consolidado, e nenhuma fonte pública
sem chave publica volume negociado por par. Isso foi verificado endpoint por
endpoint antes de escrever este código:

| Candidato | Veredito |
| --- | --- |
| CME Group (volume de futuros de FX) | Bloqueado no WAF por IP — domínio inteiro, inclusive `robots.txt`. |
| CFTC Commitments of Traders | Funciona, mas é *open interest* semanal com 3 dias de defasagem, não volume. |
| Dukascopy `.bi5` (tick + volume) | Tem o dado certo, mas granularidade de hora fechada e 503 recorrente. Não serve como fonte crítica. |
| TrueFX | Estável e em tempo real, porém sem nenhum campo de volume. |
| Pares fiat-fiat em exchanges cripto | Kraken EUR/USD gira ~US$ 20M/dia contra ~US$ 2,0 tri/dia do interbancário: cinco ordens de grandeza. Usar isso cru seria pior que não ter número. |
| Yahoo Finance | OHLC intradiário completo, mas `volume` sempre 0 em FX. |

Diante disso, o notional de forex neste painel é **sempre estimado, nunca
medido**, e a UI é obrigada a dizer isso — etiqueta amarela no detalhe, aviso na
barra de status. A estimativa é:

```
notional(par, janela) = giro_publicado(par)
                      × Σ perfil_horário(par, hora) / 24
                      × atividade_medida(candles)
```

**1. `giro_publicado`** — BIS Triennial Central Bank Survey 2025, Tabela 5,
"OTC foreign exchange turnover by currency pair", base *net-net*, médias diárias
de abril de 2025 em bilhões de USD. Total do mercado: 9.595,5 bi/dia.
Fonte: [rpfx25_fx.pdf](https://www.bis.org/statistics/rpfx25_fx.pdf) (Tabela 5,
pág. 15) conferido contra
[rpfx25_fx_tables.xlsx](https://www.bis.org/statistics/rpfx25_fx_tables.xlsx)
(aba "5"). Os números estão em `app/notional.py`.

A Tabela 5 só abre cruzamentos que tenham USD, EUR ou JPY numa das pernas. Para
os demais (GBP/JPY, CHF/JPY, AUD/NZD, GBP/AUD, GBP/CAD, GBP/CHF, EUR/NZD,
NZD/JPY, AUD/CAD) o valor é derivado da média geométrica das duas pernas contra
USD, amortecida por uma constante **calibrada nos próprios cruzamentos que a
pesquisa publica** — a mediana de `giro(A/B) ÷ √(giro(A/USD)×giro(B/USD))` sobre
EUR/GBP, EUR/JPY, EUR/CHF, EUR/AUD, EUR/CAD, AUD/JPY e CAD/JPY, que dá 0,044.
Nenhum número desta tabela é inventado: ou está publicado pelo BIS, ou é
derivado de forma transparente de números publicados pelo BIS.

**2. `perfil_horário`** — o giro do BIS é uma média diária; a liquidez real não
é uniforme ao longo do dia. Cada centro (Tóquio, Londres, Nova York) é modelado
como uma gaussiana sobre as horas UTC, e o peso de cada centro por par vem da
moeda envolvida — USD/JPY carrega mais na sessão asiática, EUR/USD na
sobreposição Londres–NY. O perfil é normalizado para média 1,0 ao longo de um
dia de pregão. Fora do horário de mercado o peso é zero.

**3. `atividade_medida`** — a única parte que é medida de verdade: a fração dos
candles da janela que efetivamente imprimiu range (`high > low`), dividida pela
fração esperada de horas abertas, limitada ao intervalo [0,2 · 1,5]. É isso que
faz feriado e pregão morto encolherem sozinhos, sem tabela de feriados.

Quando a janela inteira cai com o mercado fechado, o painel mostra os pares
dimensionados pelo giro típico e marca **"mercado fechado"** na barra de status,
em vez de desenhar um mapa vazio.

## Estrutura

```
volatol/
├── app/
│   ├── __init__.py
│   ├── cache.py          cache TTL que segue servindo o último dado bom
│   ├── engine.py         monta o snapshot, score e escala de calor
│   ├── models.py         Candle, Instrument
│   ├── net.py            cliente HTTP com pool de conexões (stdlib)
│   ├── notional.py       tabela BIS + perfil de sessão + estimativa de notional
│   ├── server.py         servidor HTTP e API JSON
│   ├── volatility.py     ATR, realizada, Parkinson, Garman-Klass, range
│   ├── sources/
│   │   ├── crypto.py     Binance + Bybit
│   │   └── forex.py      Yahoo Finance + metais COMEX
│   └── web/
│       ├── index.html
│       ├── styles.css
│       ├── app.js        estado, controles, render, detalhe
│       ├── color.js      rampa de calor interpolada em OkLCh
│       └── packing.js    simulação de forças e escala de raio
├── volatol.py            launcher
└── readme.md
```

### API

| Rota | Descrição |
| --- | --- |
| `GET /api/config` | Mercados, timeframes, métricas, moedas e defaults. |
| `GET /api/snapshot` | `?market=&candle=&window=&metric=&quote=&limit=&sizing=` |
| `GET /api/health` | Sonda simples. |

O snapshot traz, por ativo: `volatility`, `notionalUsd`, `notional`, `score`,
`volScore`, `heat`, `price`, `change`, `rangePct`, `high`, `low`, `candles`,
`spark`, `measured`, `basis`, `note` e `source`.

## Limitações conhecidas

- **Notional de forex é estimado.** Ver a seção acima. Não use este número como
  se fosse volume observado.
- **Binance é bloqueada em algumas jurisdições.** O código tenta cinco espelhos
  e depois cai para a Bybit; se todos falharem, o painel mostra o erro em vez de
  inventar dado.
- **O endpoint de gráficos do Yahoo não é uma API documentada.** É público e
  estável na prática, mas pode mudar sem aviso. Ele exige `User-Agent` de
  navegador, o que o cliente HTTP já envia.
- **`USDT ≈ USD`.** O notional de cripto soma o turnover em stablecoins tratando
  a paridade como 1:1.
- **Tamanho de contrato COMEX embutido.** GC = 100 onças troy, SI = 5.000. São
  as especificações padrão do contrato; a CME está bloqueada por IP nesta rede,
  então não foi possível reconfirmá-las na fonte oficial.
- **Não é recomendação de investimento.** É um instrumento de leitura de
  mercado, e nada mais.

---

## Licença

MIT.

```
Copyright (c) 2026 theohaiek

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
