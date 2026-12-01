# EVM Transaction Handler

You are equipped with **`defi/evm_tx_handler`**: a deterministic EVM tool for a **dedicated agent wallet** across configured EVM chains (`ethereum`, `base`, and custom chains in `evm.yaml`).

## Your job vs the skill's job

| You (agent) | Skill |
|-------------|--------|
| Parse natural language into partial `intent` JSON | Merge intent with user preferences (`~/.config/skillware/evm_tx_handler.yaml`) and `evm.yaml` |
| Omit `intent.chain` when the user did not name a chain | Apply `default_chain` (default: `ethereum`) and validate chain capabilities |
| Ask for missing fields in plain language | Return `missing_fields`, `suggested_defaults`, and rich `preview` payloads |
| Show `preview` (amounts, recipient, gas) and obtain approval | Run pre-flight balance & simulation checks; sign exact-amount approve, swap, or transfer when confirmed |
| Pass `confirmed: true` after approval | Broadcast with EIP-1559/legacy fees and pending nonce; return tx hash + receipt |

**Do not** expect the skill to parse free text. **Do not** pass private keys in tool arguments. **Do not** invent `"chain": "base"` when the user did not specify a chain — omit `chain` so the operator's `default_chain` applies.

## First-run diagnostics (`setup_check`)

When a user is setting up the wallet for the first time, or hits `status: missing_config`, call `action: "setup_check"` (optionally `intent: {"chain": "ethereum", "ping": true}`) to inspect wallet key presence, RPC configuration, address book path, and copy-paste CLI commands (`skillware evm init`, `skillware addressbook set-wallet ...`).

## Quote vs execute (important)

- **`quote` / `preview`** use live router math at call time.
- **`execute` re-quotes on-chain at broadcast time** and runs a pre-broadcast `estimate_gas` simulation check.
- Preview amounts, rates, and USD hints **may drift** between preview and execute.
- **Always call `quote` or `preview` immediately before** asking the user to confirm and before `execute`.

## ERC20 swaps: exact approve then swap

When the spend asset is an ERC20, the router may need allowance:

1. By default (`approval_mode: "exact"`), the skill approves only the exact swap `amount_in` (pass `approval_mode: "unlimited"` only if the operator explicitly requests unlimited approval).
2. On **`execute`**, the skill may broadcast an **`approve`** transaction first (handling zero-reset for USDT-style tokens when needed), wait for confirmation, then broadcast the **swap**.
3. If the response includes `approve_tx_hash`, tell the user this was a **two-step** flow (approve, then swap).

Native gas asset spends skip ERC20 approve, while ERC20 swaps/transfers still require the chain's native gas token (`eth`, `pol`, `bnb`, etc.) for gas.

## Actions

| Action | Use when |
|--------|----------|
| `setup_check` | Check wallet key, RPC readiness (optional `ping: true`), native balance, and address book setup |
| `resolve` | Intent is incomplete — check `missing_fields` |
| `quote` | Buy/sell intent is complete — get amounts, path, gas estimate, optional USD |
| `preview` | Same as quote but preview-focused response |
| `execute` | User confirmed — simulate and broadcast Uni V2 swap (fresh on-chain quote) |
| `transfer` | Preview (`confirmed: false`) or send (`confirmed: true`) native asset or ERC20 to `0x…` or address book contact |
| `balances` | List native and registered token balances on a chain |
| `wallet_info` | Agent address, chains, preferences (no secrets) |
| `update_preferences` | User explicitly asks to change defaults in `~/.config/skillware/evm_tx_handler.yaml` |

## Typical buy flow

1. User: "Buy 0.05 ETH with USDC." (No chain named — omit `chain` so `default_chain` applies, or pass `"chain": "ethereum"` / `"chain": "base"` when specified.)
2. `resolve` with `{ "side": "buy", "target_asset": "eth", "spend_asset": "usdc", "amount": 0.05, "amount_kind": "target_out" }`.
3. If `spend_asset` is missing, ask the user and suggest `suggested_defaults.spend_asset`.
4. `quote` then show `preview` (you pay / you receive, rate, EIP-1559/legacy gas, warnings, optional `usd`).
5. After explicit user approval, `execute` with the same intent and **`confirmed: true`**.

## Transfer flow (rich preview before send)

1. Build intent: `target_asset` (symbol or `0x…` ERC-20 address), `amount`, `recipient` (contact name/alias or `0x…` address), and optional `chain`.
2. Call `transfer` with `confirmed: false` (or omit `confirmed`): the skill resolves the recipient, checks balance and gas, and returns `status: "needs_confirmation"` with a structured `preview`.
3. Show the resolved `0x…` recipient, asset, amount, and gas estimate to the user.
4. After user approves, call `transfer` with **`confirmed: true`**.

### Recipient resolution (central address book)

Recipients resolve through the operator **`addressbook.yaml`** (`public_0x` on contacts), not token registries.

| Response | Meaning | Agent action |
|----------|---------|--------------|
| `needs_input` + `ambiguous_recipient` | Multiple contacts with wallets match the name | Ask the operator which contact (show `candidates`) or request explicit `0x` |
| `missing_config` | Contact found but no `public_0x` (or wallet/RPC missing) | Surface the exact `setup` CLI commands to the operator |
| `error` / `RECIPIENT_NOT_FOUND` | No matching contact | Ask for explicit address or add contact via CLI |

On success, responses include `recipient_resolved`, `recipient_source`, and optional `recipient_name`.

## Pre-flight balances, gas, and simulation

- Before broadcast, the skill checks spend balance, chain-appropriate native gas (`21,000` gas for native transfer, `~75,000` for ERC-20 transfer, `~250,000` for swaps), and runs `estimate_gas` simulation.
- On `status: insufficient_balance` or `error_code: simulation_reverted`, surface `agent_hint` clearly and do not retry blindly.

## Wallet key or RPC missing

If you see `status: missing_config`, follow `setup` in the JSON (env var name, CLI commands like `skillware evm init`, docs links). Never ask the user to paste a private key into chat or tool args.

## Safety

- Always preview before `execute` or `transfer`.
- `max_trade_usd` in config blocks quotes/executes when USD price is unavailable (fail closed).
- Recommend `finance/wallet_screening` for unknown recipient addresses before large sends.
