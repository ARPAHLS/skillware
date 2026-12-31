# Finance Agent Skills

Tools for financial analysis, blockchain interaction, and regulatory compliance.

This hub is the documentation landing page for Skillware **finance** agent skills. Runtime bundles stay at `skills/finance/<skill_name>/` with stable registry IDs `finance/<skill_name>` — do not rename those folders for search indexing.

[Skill Library](../README.md) · [Glossary](../../glossary.md) · [Sitemap](../../sitemap.md) · [Agent loops](../../usage/agent_loops.md)

## Catalog

| Skill | ID | Version | Issuer | Description |
| :--- | :--- | :--- | :--- | :--- |
| **[Ephemeral Wallet](ephemeral_wallet.md)** | `finance/ephemeral_wallet` | `0.2.1` (25 Nov 2026) | [@Hendobox](https://github.com/Hendobox) ([@ARPAHLS](https://github.com/ARPAHLS)) | Spend-capped x402 v2 sessions with quote, EIP-3009 live sign, CAIP-2 (+ `evm.yaml`), SSRF/allowlist, and idempotency. |
| **[Wallet Screening](wallet_screening.md)** | `finance/wallet_screening` | `2.1.0` (1 Nov 2026) | [@rosspeili](https://github.com/rosspeili) ([@ARPAHLS](https://github.com/ARPAHLS)) | Comprehensive risk assessment for Ethereum wallets. Checks sanctions lists (OFAC, FBI) and identifies interactions with malicious contracts (Mixers, Scams). Schema v2 verdicts, hop-1 exposure, offline-direct and optional live providers. |
| **[Token OHLCV Feed](token_ohlcv_feed.md)** | `finance/token_ohlcv_feed` | `0.1.0` (26 Dec 2026) | [@latentloop712](https://github.com/latentloop712) | Normalized OHLCV candles for tokens, DEX pools, and CEX pairs from GeckoTerminal, CoinGecko, and Binance. UTC ISO timestamps, decimal-string prices, completeness metadata, and liquidity-ranked pool resolution. |
| **[UK Companies House Handler](uk_companies_house_handler.md)** | `finance/uk_companies_house_handler` | `2.0.0` (19 Nov 2026) | [@Areen-09](https://github.com/Areen-09) ([@ARPAHLS](https://github.com/ARPAHLS)) | Deterministic UK Companies House API handler: company search, officers with deterministic role/name filtering, PSC, charges, insolvency, filing history/item lookup, 1-hop officer appointments, Document API discover/pick/download, and turn-by-turn pipeline orchestration. |

## Typical host pipelines

- Spend-capped agent HTTP pay session: `finance/ephemeral_wallet` (`create_session` → `quote` → `pay` / `revoke`).
- Screen an Ethereum address against OFAC / FBI / mixer lists before a host agent acts: `finance/wallet_screening`.
- Clean price history for a token, pool, or CEX pair: `finance/token_ohlcv_feed` (`resolve_pool` -> `fetch`).
- UK entity diligence: `finance/uk_companies_house_handler` `run_pipeline` (resolve → officers → filings).

## Load by registry ID

```python
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("finance/wallet_screening")
skill = bundle["class"]()
```

See the [Skill library](../README.md) for every category, and [install extras](../../usage/install_extras.md) for per-skill pip extras.
