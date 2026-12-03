# DeFi Agent Skills

On-chain execution and trading for dedicated agent wallets (structured intent, previews, confirmations).

This hub is the documentation landing page for Skillware **defi** agent skills. Runtime bundles stay at `skills/defi/<skill_name>/` with stable registry IDs `defi/<skill_name>` — do not rename those folders for search indexing.

[Skill Library](../README.md) · [Glossary](../../glossary.md) · [Sitemap](../../sitemap.md) · [Agent loops](../../usage/agent_loops.md)

## Catalog

| Skill | ID | Version | Issuer | Description |
| :--- | :--- | :--- | :--- | :--- |
| **[EVM Chain Reader](evm_reader.md)** | `defi/evm_reader` | `0.1.0` (29 Sep 2026) | [@rosspeili](https://github.com/rosspeili) ([@ARPAHLS](https://github.com/ARPAHLS)) | Read-only EVM state plane — token balances, allowances, view calls, multicall batches, and addressbook resolution. |
| **[EVM Transaction Handler](evm_tx_handler.md)** | `defi/evm_tx_handler` | `0.4.0` (1 Dec 2026) | [@Hendobox](https://github.com/Hendobox) ([@ARPAHLS](https://github.com/ARPAHLS)) | Setup diagnostics, chain-aware EIP-1559/legacy gas, exact approvals, Uni V2 quote/preview/execute, and rich name-based transfers across configured EVM chains. |
| **[Gas Estimator](gas_estimator.md)** | `defi/gas_estimator` | `0.1.0` (2 Dec 2026) | [@Hendobox](https://github.com/Hendobox) ([@ARPAHLS](https://github.com/ARPAHLS)) | Read-only EIP-1559 / legacy fee + gas-limit preview for native transfer, ERC-20 transfer, and Uni V2 swap. |
| **[Token Security Scanner](token_security_scanner.md)** | `defi/token_security_scanner` | `0.2.0` | [@Hendobox](https://github.com/Hendobox) ([@ARPAHLS](https://github.com/ARPAHLS)) | Read-only GoPlus token honeypot/tax/ownership report before agent trades. |

## Typical host pipelines

- Pre-trade verification and balance checks: `defi/token_security_scanner` → `defi/evm_reader` → `defi/evm_tx_handler` preview/execute.
- RPC health then fee budget then trade: `monitoring/rpc_health_probe` → `defi/gas_estimator` → `defi/evm_tx_handler` preview/execute.
- Quote, preview, then execute a Uni V2 swap or transfer from structured intent: `defi/evm_tx_handler`.
- Screen wallet then trade: `finance/wallet_screening` → `defi/evm_tx_handler` (preview / confirm before broadcast).

## Load by registry ID

```python
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("defi/evm_tx_handler")
skill = bundle["class"]()
```

See the [Skill library](../README.md) for every category, and [install extras](../../usage/install_extras.md) for per-skill pip extras.
