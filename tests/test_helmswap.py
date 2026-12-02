import json
from unittest.mock import MagicMock, patch

import pytest
from llama_index.core.tools.tool_spec.base import BaseToolSpec
from llama_index.tools.helmswap import HelmSwapToolSpec

USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
TICKET = {"quotedOutNet": "16586254", "expiresAt": 123}
QUOTE = {
    "ok": True,
    "quote": {"netOutAmount": "16586254", "minOutNet": "16503323"},
    "quoteTicket": TICKET,
    "fee": {"feeBps": 25, "disclosed": True},
    "priceImpactPct": 0.01,
}
BUILT = {
    "ok": True,
    "tx": {"to": "0xRouter", "data": "0xabcdef", "value": "10", "chainId": 8453},
    "approvals": [],
}


def resp(body, status=200):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = body
    return r


@pytest.fixture
def spec():
    return HelmSwapToolSpec(api_key="")


def test_class():
    assert issubclass(HelmSwapToolSpec, BaseToolSpec)


def test_to_tool_list_names(spec):
    names = {t.metadata.name for t in spec.to_tool_list()}
    assert names == {"get_trending_tokens", "get_helm_score", "get_swap_quote", "build_swap_transaction"}


def test_tool_descriptions_state_unsigned(spec):
    tools = {t.metadata.name: t for t in spec.to_tool_list()}
    assert "unsigned" in tools["build_swap_transaction"].metadata.description.lower()


def test_quote_calls_api(spec):
    with patch("httpx.request", return_value=resp(QUOTE)) as req:
        out = json.loads(spec.get_swap_quote("0xEeee", USDC, "10000000000000000"))
    assert out["net_out_amount"] == "16586254"
    assert out["min_out_amount"] == "16503323"
    _, url = req.call_args.args
    assert url == "https://helmswap.com/api/v1/quote"
    assert req.call_args.kwargs["params"]["chainId"] == "8453"


def test_quote_solana_maps_sol_and_sends_key():
    s = HelmSwapToolSpec(api_key="k")
    with patch("httpx.request", return_value=resp(QUOTE)) as req:
        s.get_swap_quote("SOL", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "1000", chain="solana")
    params = req.call_args.kwargs["params"]
    assert params["inputMint"].startswith("So111")
    assert req.call_args.kwargs["headers"]["X-Helm-Key"] == "k"


def test_quote_rejects_decimal_amount(spec):
    assert "smallest unit" in spec.get_swap_quote("a", "b", "0.5")


def test_unknown_chain(spec):
    assert "Unknown chain" in spec.get_swap_quote("a", "b", "1", chain="mars")


def test_build_returns_unsigned_tx(spec):
    with patch("httpx.request", side_effect=[resp(QUOTE), resp(BUILT)]) as req:
        out = json.loads(spec.build_swap_transaction("0xEeee", USDC, "10", "0xabc"))
    assert out["tx"]["to"] == "0xRouter"
    assert "never holds keys" in out["note"]
    method, url = req.call_args.args
    assert (method, url) == ("POST", "https://helmswap.com/api/v1/build-tx")
    body = req.call_args.kwargs["json"]
    assert body["recipient"] == "0xabc" and body["quoteTicket"] == TICKET


def test_build_requires_recipient(spec):
    assert "recipient" in spec.build_swap_transaction("a", "b", "1", " ")


def test_build_solana_requires_key(spec):
    assert "API key" in spec.build_swap_transaction("SOL", "m", "1", "addr", chain="solana")


def test_build_quote_only_chain(spec):
    assert "quote only" in spec.build_swap_transaction("a", "b", "1", "0xabc", chain="arbitrum")


def test_api_error_surfaces(spec):
    with patch("httpx.request", return_value=resp({"ok": False, "error": "bad pair"}, 400)):
        assert "bad pair" in spec.get_swap_quote("a", "b", "1")


# --- token discovery and Helm Score ---------------------------------------

MINT = "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"


def rpc(structured=None, is_error=False):
    result = {"isError": True, "content": [{"type": "text", "text": "nope"}]} if is_error else {"content": [], "structuredContent": structured}
    return resp({"jsonrpc": "2.0", "id": 1, "result": result})


TRENDING = {
    "feed": "final-stretch",
    "chain": "solana",
    "count": 2,
    "items": [
        {"symbol": "A", "name": "A", "chain": "solana", "address": MINT, "openInHelmSwapUrl": f"https://helmswap.com/t/solana/{MINT}"},
        {"symbol": "B", "name": "B", "chain": "solana", "address": "So11111111111111111111111111111111111111112"},
    ],
    "note": "",
}


def test_trending_calls_mcp_without_key_and_fills_links():
    spec = HelmSwapToolSpec(api_key="secret_test_key")
    with patch("httpx.request", return_value=rpc(TRENDING)) as req:
        out = json.loads(spec.get_trending_tokens(chain="solana", feed="final-stretch", limit=2))
    method, url = req.call_args.args
    assert (method, url) == ("POST", "https://helmswap.com/mcp")
    body = req.call_args.kwargs["json"]
    assert body["method"] == "tools/call"
    assert body["params"] == {"name": "get_trending_tokens", "arguments": {"chain": "solana", "feed": "final-stretch", "limit": 2}}
    assert "X-Helm-Key" not in req.call_args.kwargs["headers"]
    assert all(i["openInHelmSwapUrl"].startswith("https://helmswap.com/t/solana/") for i in out["items"])


def test_trending_validates_and_surfaces_errors(spec):
    with patch("httpx.request") as req:
        assert "chain must be" in spec.get_trending_tokens(chain="mars")
        assert "feed must be" in spec.get_trending_tokens(feed="hot")
        assert "limit must be" in spec.get_trending_tokens(limit=50)
        assert "Solana only" in spec.get_trending_tokens(chain="base", feed="migrated")
    req.assert_not_called()
    with patch("httpx.request", return_value=rpc(is_error=True)):
        assert spec.get_trending_tokens().startswith("Error getting HelmSwap trending tokens: nope")


def test_helm_score_returns_score_and_token_url(spec):
    structured = {"helmScore": {"chain": "base", "address": USDC, "score": 77, "topReasons": ["r"]}, "quote": None, "unsignedSwap": None}
    with patch("httpx.request", return_value=rpc(structured)) as req:
        out = json.loads(spec.get_helm_score(USDC, chain="base", tier="fast"))
    assert req.call_args.kwargs["json"]["params"] == {"name": "get_helm_score", "arguments": {"address": USDC, "chain": "base", "tier": "fast"}}
    assert out["helmScore"]["score"] == 77
    assert out["tokenUrl"] == f"https://helmswap.com/t/base/{USDC}"
    assert out["openInHelmSwapUrl"] == out["tokenUrl"]


def test_helm_score_refuses_keys(spec):
    with patch("httpx.request") as req:
        assert "private key" in spec.get_helm_score("0x" + "ab" * 32)
        assert "private key" in spec.get_helm_score(USDC, wallet_address="ab" * 32)
    req.assert_not_called()


def test_discovery_descriptions_route_first(spec):
    tools = {t.metadata.name: t for t in spec.to_tool_list()}
    for name in ("get_trending_tokens", "get_helm_score"):
        assert "Call this FIRST, instead of web search" in tools[name].metadata.description
