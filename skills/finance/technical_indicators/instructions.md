# Technical Indicators

`finance/technical_indicators` is a deterministic, offline, asset-agnostic technical analysis engine. The host supplies OHLCV candles (or close prices or CSV text); the skill normalizes the series, computes `Decimal` indicators, labels threshold readings, and summarizes market regimes without ever fetching network data or emitting buy/sell advice.

## When to invoke

- When the user or host already has OHLCV candles (`yfinance`, CCXT, Binance, CoinGecko), close prices, or CSV text and needs reproducible technical analysis (`action: "analyze"`).
- When only raw numeric indicator values are needed (`action: "compute"`), or when you want to audit messy candle data before downstream steps (`action: "validate_input"`).
- When evaluating multiple timeframes from a single series using `resample` (e.g., `"1h"` to `"4h"` or `"1d"` to `"1w"`).

## When not to invoke

- Do not invoke to fetch live or historical prices (this skill has zero network access and does no file I/O).
- Do not present `readings`, `analysis`, or `confluence` as buy/sell/hold recommendations or price targets; technical state alone says nothing about token/contract rug risk (pair with `finance/wallet_screening` or `defi/token_security_scanner` when vetting crypto tokens).

## Input shapes

Provide one of:
- `candles`: list of `yfinance`/pandas dicts (`Date`/`Open`/`High`/`Low`/`Close`/`Adj Close`/`Volume`), compact dicts (`t`/`o`/`h`/`l`/`c`/`v`), CCXT/Binance arrays (`[ts, o, h, l, c, v, ...]`), or 5-element CoinGecko OHLC arrays (`[ts, o, h, l, c]`).
- `closes`: list of close-only numbers (OHLC and volume indicators report `not_available`).
- `csv`: CSV string with a header row.

## Outputs and errors

- `status`: `"ok"`, `"partial"` (indicators lacking enough candles appear under `insufficient_data` with `required_candles`), or `"error"` (`no_candles`, `input_too_large`, `unparseable_candles`, `non_monotonic_time`, `all_rows_invalid`, `insufficient_for_any_indicator`).
- `input_report`: reports `format_detected`, `price_field`, `duplicates_dropped`, `out_of_order_fixed`, `invalid_rows_dropped`, `gaps_detected`, and `volume_available`.
- Always preserve `warnings`, `insufficient_data`, and `disclaimer` in host reports.
