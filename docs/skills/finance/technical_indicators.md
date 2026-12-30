# Technical Indicators

**ID**: `finance/technical_indicators`  
**Issuer**: [@Nilkamal21](https://github.com/Nilkamal21)
<!-- skill-doc-meta:begin -->
- **Version**: `0.1.0`
- **Tier**: `core`
- **Shape**: `atomic`
- **Target**: `software`
- **Tags**: `finance`, `technical_analysis`, `indicators`, `ohlcv`, `equities`, `crypto`
<!-- skill-doc-meta:end -->
<!-- skill-intent:begin -->
**Solves:** Normalize heterogeneous OHLCV candles, close series, or CSV text offline and compute deterministic technical indicators, threshold readings, regimes, divergences, and confluence scores.
**Works with:** Gemini, Claude, OpenAI, DeepSeek, Ollama, Bedrock, and MCP-compatible host loops.
**Runtime:** Pure Python stdlib (`Decimal`, `prec=28`, `ROUND_HALF_EVEN`); zero network calls, zero API keys, zero external dependencies.
<!-- skill-intent:end -->

**Recommended install:** `pip install "skillware[finance_technical_indicators]"`. See [Install extras](../../usage/install_extras.md).

[Skill Library](../README.md) · [Finance hub](README.md) · [Glossary](../../glossary.md) · [Testing](../../TESTING.md)

Deterministic, offline, asset-agnostic **technical analysis engine**. Accepts equities, FX, commodities, or crypto candles from any host source (`yfinance`, `pandas`, CCXT/Binance, CoinGecko, close-only arrays, or CSV text), normalizes timestamps and prices in `Decimal`, and returns three structured layers: numeric **indicators**, threshold **readings**, and descriptive **analysis** (regimes, divergences, MA cross recency, support/resistance, Fibonacci, and confluence). **Descriptive state only — never a buy/sell signal or investment advice.**

## Capabilities

| Action | Description |
| :--- | :--- |
| `analyze` | Normalize candles, compute indicators, label threshold readings, and assemble regimes, divergences, support/resistance, Fibonacci, and confluence (default) |
| `compute` | Normalize candles and return numeric indicator values + `insufficient_data` / `warnings` only |
| `validate_input` | Normalize and audit candle shape, timestamps, duplicates, gaps, and volume availability without computing indicators |

### Indicator catalog

- **Trend:** `sma`, `ema`, `wma`, `macd`, `adx`, `parabolic_sar`, `ichimoku` (`senkou_span_a` and `senkou_span_b` are the latest forward-projected cloud spans)
- **Momentum:** `rsi`, `stochastic`, `stoch_rsi`, `cci`, `williams_r`, `roc`
- **Volatility:** `bollinger`, `atr`, `keltner`, `realized_volatility`, `max_drawdown`
- **Volume:** `obv`, `vwap`, `mfi`, `volume_sma_ratio`, `cmf` (returns `not_available` when volume is absent or all-zero)
- **Structure:** `pivots`, `support_resistance`, `fibonacci`, `high_low_distance`

## Environment

No environment variables or API keys are required. All price acquisition stays host-side.

## Host data snippets (yfinance and CCXT)

Pass host-fetched candles directly into `skill.execute(...)` without reshaping:

```python
import yfinance as yf
from skillware.core.loader import SkillLoader

df = yf.download("AAPL", period="1y", interval="1d", progress=False)
candles = df.reset_index().to_dict("records")

skill = SkillLoader.load_skill("finance/technical_indicators")["class"]()
report = skill.execute({"action": "analyze", "symbol": "AAPL", "candles": candles})
print(report["analysis"]["trend_regime"], report["analysis"]["confluence"])
```

```python
import ccxt
from skillware.core.loader import SkillLoader

exchange = ccxt.binance()
ohlcv = exchange.fetch_ohlcv("ETH/USDT", timeframe="1h", limit=200)

skill = SkillLoader.load_skill("finance/technical_indicators")["class"]()
report = skill.execute({"action": "analyze", "symbol": "ETH/USDT", "candles": ohlcv})
print(report["analysis"]["summary"])
```

## Bundle layout

The skill lives in `skills/finance/technical_indicators/`. Roles: [Skill anatomy](../../introduction.md#skill-anatomy). **Contract** — `manifest.yaml`. **Assurance** — `test_skill.py` + `fixtures/`.

### Effect (`skill.py`, `normalizer.py`, `indicators.py`, `resample.py`, `analysis.py`)

Pure-Python `Decimal` normalizer (6 input formats), 27 indicator calculators, deterministic multi-timeframe `resample`, and template-based regime/confluence analyzer.

### Directive (`instructions.md`)

Input shape guidance, partial/error handling, and strict descriptive-only non-advice rules.

## Usage Examples

Guides: [Usage index](../../usage/README.md) · [Agent loops](../../usage/agent_loops.md) · [API keys](../../usage/api_keys.md).

See [`examples/technical_indicators_demo.py`](../../../examples/technical_indicators_demo.py) for an offline runnable demo across yfinance-style records, CoinGecko OHLC, close-only series, CSV input, and `1h -> 4h` resampling.

Use `bundle["class"]()` in the snippets below; explicit `bundle["module"].TechnicalIndicatorsSkill()` also works.

Sample user message: *Analyze these daily OHLCV candles with RSI, MACD, Bollinger Bands, and trend regimes.*

```python
USER_MESSAGE = (
    "Analyze these daily OHLCV candles with action analyze and "
    "indicators ['rsi', 'macd', 'bollinger', 'atr', 'adx', 'sma']."
)
```

### Gemini

```python
import os

import google.genai as genai
from google.genai import types
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
# Swap models in one place (env var or default). Full list: https://aistudio.google.com/docs/models
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
bundle = SkillLoader.load_skill("finance/technical_indicators")
skill = bundle["class"]()
client = genai.Client()
gemini_tool = SkillLoader.to_gemini_tool(bundle)
response = client.models.generate_content(
    model=GEMINI_MODEL,
    contents=USER_MESSAGE,
    config=types.GenerateContentConfig(
        tools=[gemini_tool],
        system_instruction=bundle["instructions"],
    ),
)
for part in response.candidates[0].content.parts:
    if part.function_call:
        result = skill.execute(dict(part.function_call.args))
        print(result["status"], result.get("analysis", {}).get("summary"))
```

### Claude

```python
import os

import anthropic
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("finance/technical_indicators")
skill = bundle["class"]()
client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
tools = [SkillLoader.to_claude_tool(bundle)]
response = client.messages.create(
    model="claude-haiku-4-5-20251001",
    max_tokens=1024,
    system=bundle["instructions"],
    tools=tools,
    messages=[{"role": "user", "content": USER_MESSAGE}],
)
for block in response.content:
    if block.type == "tool_use":
        result = skill.execute(dict(block.input))
        print(result["status"], result.get("analysis", {}).get("summary"))
```

### OpenAI

```python
import json
import os

from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("finance/technical_indicators")
skill = bundle["class"]()
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
tools = [SkillLoader.to_openai_tool(bundle)]
response = client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {"role": "user", "content": USER_MESSAGE},
    ],
    tools=tools,
)
msg = response.choices[0].message
if msg.tool_calls:
    args = json.loads(msg.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["status"], result.get("analysis", {}).get("summary"))
```

### DeepSeek

```python
import json
import os

from openai import OpenAI
from skillware.core.env import load_env_file
from skillware.core.loader import SkillLoader

load_env_file()
bundle = SkillLoader.load_skill("finance/technical_indicators")
skill = bundle["class"]()
client = OpenAI(
    api_key=os.environ.get("DEEPSEEK_API_KEY"),
    base_url="https://api.deepseek.com",
)
tools = [SkillLoader.to_openai_tool(bundle)]
response = client.chat.completions.create(
    model="deepseek-chat",
    messages=[
        {"role": "system", "content": bundle["instructions"]},
        {"role": "user", "content": USER_MESSAGE},
    ],
    tools=tools,
)
msg = response.choices[0].message
if msg.tool_calls:
    args = json.loads(msg.tool_calls[0].function.arguments)
    result = skill.execute(args)
    print(result["status"], result.get("analysis", {}).get("summary"))
```

### Ollama

```python
import json

from skillware.core.loader import SkillLoader

bundle = SkillLoader.load_skill("finance/technical_indicators")
skill = bundle["class"]()
args = {
    "action": "analyze",
    "symbol": "SAMPLE",
    "closes": [100 + i * 0.4 for i in range(40)],
    "indicators": ["rsi", "macd", "bollinger"],
}
result = skill.execute(args)
print(json.dumps(result, indent=2))
```

## Limitations (v0.1)

- Never fetches market data or reads files on disk.
- No candlestick pattern recognition, backtesting, or price forecasting.
- Descriptive technical state only — not investment advice.

---

<!-- skill-history:begin -->
## Skill history

Commits that touched this skill bundle or its catalog page ([`finance/technical_indicators`](https://github.com/ARPAHLS/skillware/tree/main/skills/finance/technical_indicators)).

| Commit | Description | Date | Version | Contributors |
| :--- | :--- | :--- | :--- | :--- |
| `TBD` | feat(finance): add technical_indicators v0.1.0 (#525) | 28 Dec 2026 | `0.1.0` | [@Nilkamal21](https://github.com/Nilkamal21) |
<!-- skill-history:end -->
