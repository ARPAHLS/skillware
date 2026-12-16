# EVM Explorer Exporter Instructions

You are equipped with the `data_engineering/evm_explorer_exporter` skill. Use it to **fetch or parse** EVM transaction history into canonical rows before `finance/wallet_screening` — never score risk inside this skill.

## When to use
* Host needs paginated explorer history (`txlist` / `tokentx` / `internal`) for an Ethereum address.
* Operator supplies a local Etherscan CSV and wants the same canonical row shape offline (air-gapped).
* Upstream of `finance/wallet_screening` v2 when separating acquisition from forensics.

## How to call
1. **`fetch_address_txs`** — required `address`, optional `chain` (default `ethereum`), `mode` (`txlist` | `tokentx` | `internal`), `max_pages` (1–10). Needs `ETHERSCAN_API_KEY` via host config/env.
2. **`parse_csv`** — required `path` to a local CSV; optional `address` (sets `direction`), optional `mapping_profile` (default `etherscan_csv`).

## How to interpret (Compliance Officer)
1. **`status: ok`**: pass `rows` to the host / `wallet_screening`. Check `truncated` — if true, history is incomplete; do not claim exhaustive coverage.
2. **`status: missing_config | error`**: **halt** automated screening that depends on this export; do not invent hashes or counterparties.
3. **`direction`**: `in` / `out` / `self` / `unknown` relative to the wallet address (or CSV Value_IN/OUT when address omitted).
4. **`provenance.report_hash`**: mention only if the operator asks about audit integrity.

## Safety
* Do not log wallet addresses or echo API keys.
* Do not run sanctions / mixer / hop-1 scoring here — that is `finance/wallet_screening`.
* Base live fetch and non-EVM chains are out of scope for v0.1.
