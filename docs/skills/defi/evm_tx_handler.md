# EVM Transaction Handler

**ID**: `defi/evm_tx_handler`  
**Issuer**: [@Hendobox](https://github.com/Hendobox) ([@ARPAHLS](https://github.com/ARPAHLS))
<!-- skill-doc-meta:begin -->
- **Version**: `0.4.0` — 1 Dec 2026
- **Tier**: `core`
- **Shape**: `workflow`
- **Target**: `software`
- **Tags**: `web3`, `evm`, `transaction`, `signing`, `wallet`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Quote, preview, and execute Uniswap V2 swaps and transfers from structured intent on Ethereum or Base.
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, and Bedrock-compatible host loops.
**Runtime:** Needs `AGENT_WALLET_PRIVATE_KEY` and a chain RPC URL for live execution.
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[defi_evm_tx_handler]"`. See [Install extras](../../usage/install_extras.md).

[Skill Library](../README.md) · [DeFi](README.md) · [Testing](../../TESTING.md)

Structured EVM operations for a **dedicated agent wallet**: resolve trade intent, quote Uniswap V2 swaps, preview outcomes, execute swaps, and send native/ERC20 transfers on Ethereum and Base.

## Capabilities

| Action | Description |
|--------|-------------|
| `setup_check` | Self-diagnose wallet key, RPC readiness (optional `ping: true`), native balance, address book, and CLI commands |
| `resolve` | Merge intent with user preferences (`~/.config/skillware/evm_tx_handler.yaml`) and YAML registries; surface missing fields |
| `quote` / `preview` | On-chain Uni V2 quote (buy/sell) with chain-aware EIP-1559/legacy gas; optional CoinGecko USD in preview |
| `execute` | Exact-amount approve by default (with USDT zero-reset) + pre-broadcast simulation + Uni V2 swap |
| `transfer` | Rich preview (`confirmed: false`) or sign and send (`confirmed: true`) native asset or ERC20 (symbol or `0x…`) |
| `balances` | Native asset (using chain `native_symbol`/`native_decimals`) and registered token balances |
| `wallet_info` | Address, supported chains, swap-supported chains, preferences path (no secrets) |
| `update_preferences` | Persist allowed keys (`default_chain`, `approval_mode`, `allow_public_rpc_fallback`, etc.) to `~/.config/skillware/evm_tx_handler.yaml` |

## Bundle layout

The skill lives in `skills/defi/evm_tx_handler/`. [Skill anatomy](../../introduction.md#skill-anatomy). Vocabulary: [glossary](../../glossary.md). **Contract** — manifest in the bundle. **Directive** — `instructions.md`. **Effect** — `skill.py`. **Reference** — `data/` (chains, tokens, address book YAML). **Assurance** — `test_skill.py`.

## Environment

| Variable | Required | Purpose |
| :--- | :--- | :--- |
| `AGENT_WALLET_PRIVATE_KEY` | Yes (for signing) | **Dedicated agent wallet only** — hex private key in `.env`, never in tool args or YAML |
| `ETHEREUM_RPC_URL` | If using `ethereum` | JSON-RPC |
| `BASE_RPC_URL` | If using `base` | JSON-RPC |
| `COINGECKO_API_KEY` | No | USD preview and `max_trade_usd` enforcement |
| `EVM_ALLOW_PUBLIC_RPC_FALLBACK` | No | Optional (`1`/`true`) read-only public RPC fallback for `balances`/`quote` when chain RPC URL is unset (never used silently for signing) |

### RPC setup (shared across defi skills)

Run `skillware evm init`, set `ETHEREUM_RPC_URL` / `BASE_RPC_URL` in `.env`, then `skillware evm chains list` to confirm readiness. Full guide: [EVM operator config](../../usage/evm_operator_config.md). Custom chains and tokens from operator `evm.yaml` merge with bundled registries at runtime.

### Transfers by contact name

Configure recipients in the shared address book — `skillware addressbook init`, then `skillware addressbook set-wallet <contact_id> <0x…>`. The skill resolves `recipient` against contact id, display name, and aliases; multiple wallet matches return `status: needs_input` with `ambiguous_recipient.candidates`. Operator guide: [Address book operator config](../../usage/addressbook_operator_config.md) · CLI: [`skillware addressbook`](../../usage/cli.md#skillware-addressbook).

### Dedicated agent wallet (required for signing)

1. Create a **new wallet** used only for this agent (limited funds).
2. Add the private key to `.env` as `AGENT_WALLET_PRIVATE_KEY` (or the name in `private_key_env` inside `config.yaml`).
3. Load `.env` via `skillware.core.env.load_env_file()` before calling the skill.
4. **Never** use a personal, treasury, or exchange hot wallet. **Never** pass the key in chat or tool arguments.

If the key or chain RPC is missing, the skill returns `status: missing_config` with setup guidance (see `setup` in the JSON and [API keys for skills](../../usage/api_keys.md)). Run `action: "setup_check"` (optionally `intent: {"chain": "ethereum", "ping": true}`) to inspect wallet key, RPCs, native balance, and address book readiness in one call.

Long-term defaults (`default_chain`, `approval_mode`, `slippage_bps`, `allow_public_rpc_fallback`, etc.) are persisted via `action: "update_preferences"` to `~/.config/skillware/evm_tx_handler.yaml` (never inside `site-packages`). See `skills/defi/evm_tx_handler/config.yaml.example` for all supported keys.

## Agent notes

- **Preview drift:** `execute` builds a fresh on-chain quote at broadcast and runs a pre-broadcast `estimate_gas` simulation; amounts may differ from the last preview.
- **Quote before confirm:** Call `quote` / `preview` immediately before user approval and `execute`.
- **Rich transfer previews:** Calling `transfer` with `confirmed: false` resolves the recipient (`0x…`), checks balance, and estimates gas before signing.
- **ERC20 exact approvals:** By default (`approval_mode: "exact"`), swaps approve only the exact `amount_in` (handling zero-reset for USDT-style tokens) before broadcasting the swap (see `approve_tx_hash` in the response).
- **Balances:** Insufficient funds return `status: insufficient_balance` with `agent_hint` before any transaction is sent (`21,000` gas buffer for native transfers, `75,000` for ERC-20 transfers, `250,000` for swaps).

## Registry data

- Bundled `data/chains.yaml` + operator **`evm.yaml`** (via `skillware.core.evm_config`) — chain IDs, RPC env keys, explorers, Uni V2 routers  
- `data/tokens.yaml` — symbol → contract per chain  
- Central **`addressbook.yaml`** (`public_0x` on contacts) via `skillware addressbook` — legacy bundled `data/addressbook.yaml` labels still work as fallback

## Usage Examples

Guides: [Usage index](../../usage/README.md) · [Agent loops](../../usage/agent_loops.md) · [API keys](../../usage/api_keys.md).


Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].ClassName()` also works.

Sample flows:

1. **Swap quote:** *“Buy 10 DEGEN on Base with USDC”* → `resolve` → `quote` → `preview` → user confirms → `execute` with `confirmed: true`.
2. **Transfer by contact name:** *“Send 1 USDC to Alice on Base”* → `transfer` with `recipient: "alice"` (address book alias → `public_0x`) → preview → `confirmed: true`. Requires `skillware addressbook set-wallet alice <0x…>` beforehand.

### Runnable examples

See [examples/README.md](../../../examples/README.md).

| Provider | Script |
| :--- | :--- |
| Gemini | `examples/gemini_evm_tx_handler.py` |
| Claude | `examples/claude_evm_tx_handler.py` |

**Demo mode (no live keys):** `EVM_TX_HANDLER_EXAMPLE_DEMO=1 python examples/gemini_evm_tx_handler.py`

### Gemini

```python
import os
import google.genai as genai
from google.genai import types
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
# Swap models in one place (env var or default). Full list: https://aistudio.google.com/docs/models
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-4-neon")
bundle = SkillLoader.load_skill("defi/evm_tx_handler")
skill = bundle["class"]()
client = genai.Client()
tool = SkillLoader.to_gemini_tool(bundle)

intent = {
    "side": "buy",
    "chain": "base",
    "target_asset": "degen",
    "spend_asset": "usdc",
    "amount": 10,
    "amount_kind": "target_out",
}

response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents="Resolve and quote a buy of 10 DEGEN on Base with USDC.",
    config=types.GenerateContentConfig(
        tools=[tool],
        system_instruction=bundle["instructions"],
    ),
)
for part in response.candidates[0].content.parts:
    if part.function_call:
        result = skill.execute(dict(part.function_call.args))
        print(result["status"])
# After preview + user approval: skill.execute({"action": "execute", "intent": intent, "confirmed": True})

# Transfer by contact name (addressbook alias → public_0x):
transfer = skill.execute(
    {
        "action": "transfer",
        "intent": {
            "chain": "base",
            "target_asset": "usdc",
            "amount": 1,
            "recipient": "alice",
        },
    }
)
print(transfer["status"])  # preview | needs_input | missing_config
# skill.execute({**transfer_payload, "confirmed": True}) after operator approval
```

### Claude

```python
import os
import anthropic
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("defi/evm_tx_handler")
skill = bundle["class"]()
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
tools = [SkillLoader.to_claude_tool(bundle)]
intent = {
    "side": "buy",
    "chain": "base",
    "target_asset": "degen",
    "spend_asset": "usdc",
    "amount": 10,
    "amount_kind": "target_out",
}
response = client.messages.create(
    model="claude-haiku-4-5-20251001",
    max_tokens=1024,
    system=bundle["instructions"],
    tools=tools,
    messages=[{"role": "user", "content": "Quote a buy of 10 DEGEN on Base with USDC."}],
)
for block in response.content:
    if block.type == "tool_use":
        result = skill.execute(dict(block.input))
        print(result["status"])

# Transfer by contact name:
transfer = skill.execute(
    {
        "action": "transfer",
        "intent": {
            "chain": "base",
            "target_asset": "usdc",
            "amount": 1,
            "recipient": "alice",
        },
    }
)
print(transfer["status"])
```

### OpenAI

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("defi/evm_tx_handler")
skill = bundle["class"]()
openai_tool = SkillLoader.to_openai_tool(bundle)
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {"role": "user", "content": "Quote a buy of 10 DEGEN on Base with USDC."},
    ],
    tools=[openai_tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["status"])

transfer = skill.execute(
    {
        "action": "transfer",
        "intent": {
            "chain": "base",
            "target_asset": "usdc",
            "amount": 1,
            "recipient": "alice",
        },
    }
)
print(transfer["status"])
```

### DeepSeek

```python
import json
import os
from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("defi/evm_tx_handler")
skill = bundle["class"]()
deepseek_tool = SkillLoader.to_deepseek_tool(bundle)
client = OpenAI(
    api_key=os.environ.get("DEEPSEEK_API_KEY"),
    base_url="https://api.deepseek.com",
)
response = client.chat.completions.create(
    model="deepseek-chat",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {"role": "user", "content": "Quote a buy of 10 DEGEN on Base with USDC."},
    ],
    tools=[deepseek_tool],
)
message = response.choices[0].message
if message.tool_calls:
    args = json.loads(message.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["status"])

transfer = skill.execute(
    {
        "action": "transfer",
        "intent": {
            "chain": "base",
            "target_asset": "usdc",
            "amount": 1,
            "recipient": "alice",
        },
    }
)
print(transfer["status"])
```

### Ollama (prompt mode)

```python
import json
from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("defi/evm_tx_handler")
skill = bundle["class"]()
intent = {
    "side": "buy",
    "chain": "base",
    "target_asset": "degen",
    "spend_asset": "usdc",
    "amount": 10,
    "amount_kind": "target_out",
}
prompt = (
    "You may call tools as JSON blocks.\n"
    f"Tool: {bundle['manifest']['name']}\n"
    f"Instructions:\n{bundle['instructions']}\n"
    "User: Quote a buy of 10 DEGEN on Base with USDC."
)
print(prompt)
result = skill.execute({"action": "quote", "intent": intent})
print(json.dumps(result, indent=2))

transfer = skill.execute(
    {
        "action": "transfer",
        "intent": {
            "chain": "base",
            "target_asset": "usdc",
            "amount": 1,
            "recipient": "alice",
        },
    }
)
print(json.dumps(transfer, indent=2))
```

## Limitations

- Swaps use Uniswap V2 routers on chains with `router_v2` and `weth` configured (Ethereum + Base by default); `balances` and `transfer` work on all enabled chains in `evm.yaml`.  
- No cross-chain bridges, Uniswap V3/V4 aggregators, or ERC-4337/EIP-7702 gasless paymasters (EOA transactions require the chain's native gas token).  
- Create and fund the agent wallet outside the skill; key only in `.env`.

## Security

- Fail closed on missing RPC, registry entries, missing wallet key, or USD price when `max_trade_usd` is set.  
- `confirm_before_send` blocks execute/transfer until `confirmed: true`.  
- Not financial or legal advice; agents can mis-parse NL — always preview.

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`defi/evm_tx_handler`](https://github.com/ARPAHLS/skillware/tree/main/skills/defi/evm_tx_handler)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| [`84e88ad`](https://github.com/ARPAHLS/skillware/commit/84e88ad01c5) | feat(defi): evm_tx_handler v0.4.0 EIP-1559/legacy gas fix, setup_check, user config persistence, multi-chain native balances, rich transfer preview, exact approvals, and simulation suite (#521) | 1 Dec 2026 | `0.4.0` | [@rosspeili](https://github.com/rosspeili) |
| [`05e3f04`](https://github.com/ARPAHLS/skillware/commit/05e3f04874cb8928afeea2844a8ad021667da3a0) | feat(catalog): backfill Manifest v2 taxonomy and establish tag governance policy (#440) | 19 Oct 2026 | `0.3.0` | [@rosspeili](https://github.com/rosspeili) |
| [`85d29f4`](https://github.com/ARPAHLS/skillware/commit/85d29f48bb4656af9ef3141d25c532cc5c7912b7) | docs: addressbook guide, evm tokens list, and example polish (#373, #374) | 23 Sep 2026 | `0.3.0` | [@rosspeili](https://github.com/rosspeili) |
| [`004e8cb`](https://github.com/ARPAHLS/skillware/commit/004e8cbd82) | feat(core): shared addressbook public_0x and evm_tx_handler v0.3.0 (#373, #374) | 23 Sep 2026 | `0.3.0` | [@rosspeili](https://github.com/rosspeili) |
| [`790787d`](https://github.com/ARPAHLS/skillware/commit/790787d0e72262ddfeb26f747f880012ca2b1ca6) | docs: five-provider Usage Examples guard and catalog loop backfill (#347) | 10 Sep 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`12fbd1a`](https://github.com/ARPAHLS/skillware/commit/12fbd1a11bdf66250008afc59df7048935eafc73) | docs: adopt Skill anatomy vocabulary on catalog page (#319) | 1 Sep 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`bca8181`](https://github.com/ARPAHLS/skillware/commit/bca8181) | Add category and per-skill pip extras with manifest sync (#236). (#256) | 16 Jul 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`4814478`](https://github.com/ARPAHLS/skillware/commit/4814478) | Fix: to_gemini_tool to return types.Tool object. Fixes #223 (#229) | 10 Jul 2026 | `0.2.0` | [@Areen-09](https://github.com/Areen-09) |
| [`0d550d0`](https://github.com/ARPAHLS/skillware/commit/0d550d0) | docs: sweep vision, bundle class usage, and README Mermaid | 8 Jul 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`91bef48`](https://github.com/ARPAHLS/skillware/commit/91bef48) | docs: document manifest ID alignment and provider tool names (#201) | 1 Jul 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`673e227`](https://github.com/ARPAHLS/skillware/commit/673e227) | fix: align pdf_form_filler and evm_tx_handler manifest names with registry paths | 1 Jul 2026 | `0.2.0` | [@rosspeili](https://github.com/rosspeili) |
| [`6ecd350`](https://github.com/ARPAHLS/skillware/commit/6ecd350) | style(defi): format evm_tx_handler for black CI (#142) | 5 Jun 2026 | `0.2.0` | [@Hendobox](https://github.com/Hendobox) |
| [`cad61be`](https://github.com/ARPAHLS/skillware/commit/cad61be) | docs(defi): polish evm_tx_handler for merge (#142) | 4 Jun 2026 | `0.2.0` | [@Hendobox](https://github.com/Hendobox) |
| [`0c9c475`](https://github.com/ARPAHLS/skillware/commit/0c9c475) | feat(defi): implement evm_tx_handler execute flow (#142) | 2 Jun 2026 | `0.2.0` | [@Hendobox](https://github.com/Hendobox) |
| [`93117b4`](https://github.com/ARPAHLS/skillware/commit/93117b4) | feat(defi): add evm_tx_handler PR1 (quote, preview, transfer) Introduce defi/evm_tx_handler for a dedicated EVM agent wallet on Ethereum and Base. First PR ships resolve, quote, preview, transfer, balances, wallet_info, and update_preferences with YAML registries and mocked Web3 tests. Swap execute is stubbed for a follow-up PR. | 1 Jun 2026 | `0.1.0` | [@Hendobox](https://github.com/Hendobox) |
<!-- skill-history:end -->
