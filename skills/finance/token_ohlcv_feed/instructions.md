# Token OHLCV Feed Instructions

You are equipped with the `finance/token_ohlcv_feed` skill. Use it to fetch **normalized OHLCV candles** for a token or DEX pool. It does acquisition and normalization only; it never computes indicators or gives trading signals.

## When to use
* The user or a downstream step needs price history for a token, pool, or pair.
* Before `finance/technical_indicators` or any host analysis that expects clean candles.

## How to call
1. **`resolve_pool`** - required `chain`, `token`. Optional `limit` (pools, default 5, max 20). Returns pools ranked by `liquidity_usd`. Use it to choose a pool when the token trades in several.
2. **`fetch`** - give either `chain` plus `token` or `pool_address` (on-chain), or `pair` such as `BTC/USDT` (CEX). Optional `interval` (`1m` `5m` `15m` `1h` `4h` `1d`, default `1h`), `limit` (default 100, max 1000), `source`. With `token`, the top-liquidity pool is used.

## Choosing a source
* `auto` (default): `pair` goes to `binance`; `chain` plus `token` / `pool_address` goes to `geckoterminal`. Do not mix them.
* `geckoterminal`: on-chain pools, all intervals, volume included.
* `coingecko`: `token` only, `4h` only, no volume (`v` is `null`). Choose it explicitly; `auto` never picks it.
* `binance`: CEX spot pairs, all intervals. The newest candle may still be forming.

## How to interpret (Compliance Officer)
1. **`status: ok`**: `candles` are ascending, deduplicated, UTC timestamps, prices as decimal strings. Keep them as strings; do not round-trip through floats.
2. **`v: null`**: the source has no volume (`coingecko`). Do not treat it as zero volume.
3. **`complete: false`**: fewer candles than requested, gaps, or dropped rows. Say so before drawing conclusions.
4. **`stale: true`**: the newest candle is more than 2 intervals old. Do not present it as current.
5. **`gaps_detected > 0`**: slots with no trades are missing. Never fill or interpolate them.
6. **`status: error`**: halt. Report `error_code`. On `rate_limited`, wait and retry later; on `unsupported_interval`, pick a supported interval or another source. Never switch sources silently or invent prices.

## Safety
* Read-only HTTP GET to allowlisted hosts only.
* Never ask for or echo API keys.
* Market data only - not financial advice, not a prediction.
