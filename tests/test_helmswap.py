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
    assert names == {"get_swap_quote", "build_swap_transaction"}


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
