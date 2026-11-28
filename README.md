# LlamaIndex Tool: HelmSwap

`HelmSwapToolSpec` gives a LlamaIndex agent two tools for [HelmSwap](https://helmswap.com), a non-custodial swap terminal:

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
    system_prompt="Quote swaps and build unsigned transactions. Never ask for private keys.",
)
print(await agent.run("Quote 0.01 ETH to USDC on Base"))
```

Amounts are integers in the token's smallest unit (0.01 ETH is `10000000000000000`).

## Configuration

- `HELMSWAP_API_KEY` (optional): free key from https://helmswap.com/developers, sent as the `X-Helm-Key` header. Required only to build Solana transactions. It is an API key, not a wallet key.
- `HELMSWAP_BASE_URL` (optional): API host, default `https://helmswap.com`.
