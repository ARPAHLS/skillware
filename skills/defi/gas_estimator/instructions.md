# Gas Estimator Instructions

You are equipped with the `defi/gas_estimator` skill. Use it for **read-only** EIP-1559 (or legacy) fee previews before an agent spends gas.

## When to use
* After `monitoring/rpc_health_probe` confirms the RPC is healthy.
* Before `defi/evm_tx_handler` `preview` / `execute`, or any host budget check.
* When the user asks for low / medium / high gas for a transfer or Uni V2 swap.

## How to call
1. **`estimate`** — required `chain`, `operation` (`native_transfer` | `erc20_transfer` | `uni_v2_swap`), optional `gas_tier` (`low` | `medium` | `high`, default `medium`), optional `eth_usd`, optional `to` (0x or address-book contact).

## How to interpret (Compliance Officer)
1. **`status: ok`**: use `gas_limit`, fee fields, and `estimated_cost_native` (and `estimated_cost_usd` if present) for host budgeting — then proceed to preview/execute only if the host accepts the cost.
2. **`status: missing_config | error`**: **halt** automated spend; do not invent gwei from training data.
3. **`fee_type: legacy`**: chain/RPC exposed no base fee — quote uses `gas_price_gwei`, not 1559 fields.
4. Template `gas_limit` values are capped constitution defaults, not live `eth_estimateGas` simulations in v0.1.

## Safety
* Read-only — never ask for or use private keys with this skill.
* Do not claim L2 L1/blob data fees; that is out of scope for v0.1.
* Actual inclusion cost at broadcast may differ — re-check near execute time.
