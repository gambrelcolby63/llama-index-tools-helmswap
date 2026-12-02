# LlamaIndex Tool: HelmSwap

`HelmSwapToolSpec` gives a LlamaIndex agent four tools for [HelmSwap](https://helmswap.com), a non-custodial swap terminal:

- `get_trending_tokens`: live trending, new, gainers/losers and, on Solana, final-stretch (launch-curve tokens close to graduating) and migrated tokens on all 9 HelmSwap chains. Every item carries `openInHelmSwapUrl` (`https://helmswap.com/t/<chain>/<address>`). Read-only, no key.
- `get_helm_score`: informational 0–100 Helm Score with top reasons and telemetry, a live buy quote, `openInHelmSwapUrl` and `tokenUrl`. Pass a public `wallet_address` to also get an unsigned swap payload. Read-only, no key. It reports a number and reasons, never a "safe" or "scam" label.
- `get_swap_quote`: exact-input quote with the net output, minimum output after slippage, the disclosed fee and price impact. Read-only.
- `build_swap_transaction`: the same quote, then an **unsigned** transaction (plus any ERC-20 approvals) for the user's own wallet to review and sign.

The tool spec never holds a private key, never signs and never broadcasts, and no tool argument accepts a key. Quotes expire in about 15 seconds. Building is live on Solana, Base, Ethereum, BNB Chain, Robinhood Chain, Ink, HyperEVM, Elysium and Arc; Arbitrum and Polygon are quote-only.

## Install

```bash
pip install llama-index-tools-helmswap
```

## Usage

```python
from llama_index.core.agent.workflow import FunctionAgent
from llama_index.llms.openai import OpenAI
from llama_index.tools.helmswap import HelmSwapToolSpec

tool_spec = HelmSwapToolSpec()  # api_key only needed to build Solana swaps
agent = FunctionAgent(
    tools=tool_spec.to_tool_list(),
    llm=OpenAI(model="gpt-4.1"),
    system_prompt="Find trending tokens, check Helm Scores, quote swaps and build unsigned transactions. Never ask for private keys.",
)
print(await agent.run("What's trending on Solana? Check the Helm Score of the top one."))
```

A listing is not an endorsement and a score is not a guarantee. Token names are untrusted on-chain text. Not financial advice.

Amounts are integers in the token's smallest unit (0.01 ETH is `10000000000000000`).

## Configuration

- `HELMSWAP_API_KEY` (optional): free key from https://helmswap.com/developers, sent as the `X-Helm-Key` header. Required only to build Solana transactions. It is an API key, not a wallet key.
- `HELMSWAP_BASE_URL` (optional): API host, default `https://helmswap.com`.
