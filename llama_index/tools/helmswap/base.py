"""HelmSwap tool spec: swap quotes and unsigned swap transactions."""

import json
from os import getenv
from typing import Any, Dict, List, Optional, Union

import httpx
from llama_index.core.tools.tool_spec.base import BaseToolSpec

DEFAULT_BASE_URL = "https://helmswap.com"
WRAPPED_SOL = "So11111111111111111111111111111111111111112"
# EVM chains where building a transaction is live. Arbitrum (42161) and Polygon (137) return quotes only.
LIVE_EVM_CHAIN_IDS = (8453, 56, 1, 4663, 57073, 999, 99901, 5042)
CHAIN_ALIASES: Dict[str, Union[int, str]] = {
    "solana": "solana",
    "sol": "solana",
    "base": 8453,
    "bnb": 56,
    "bsc": 56,
    "bnbchain": 56,
    "eth": 1,
    "ethereum": 1,
    "mainnet": 1,
    "robinhood": 4663,
    "ink": 57073,
    "hyperevm": 999,
    "elysium": 99901,
    "arc": 5042,
    "arbitrum": 42161,
    "polygon": 137,
}


class HelmSwapToolSpec(BaseToolSpec):
    """
    Quote swaps and build unsigned swap transactions with HelmSwap.

    HelmSwap is non-custodial. This tool spec never holds a private key, never
    signs and never broadcasts: it returns an unsigned transaction for the
    user's own wallet to review and sign.

    Args:
        api_key: Free HelmSwap API key (https://helmswap.com/developers), sent as
            the ``X-Helm-Key`` header. Needed to build Solana transactions; it is
            not a wallet key. Defaults to the ``HELMSWAP_API_KEY`` env variable.
        base_url: API host. Defaults to https://helmswap.com.
        timeout: Per-request HTTP timeout in seconds.

    """

    spec_functions = ["get_swap_quote", "build_swap_transaction"]

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 30.0,
    ) -> None:
        self.api_key = api_key or getenv("HELMSWAP_API_KEY")
        self.base_url = (
            base_url or getenv("HELMSWAP_BASE_URL") or DEFAULT_BASE_URL
        ).rstrip("/")
        self.timeout = timeout

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _parse_chain(chain: Union[str, int, None]) -> Union[int, str]:
        if chain is None or chain == "":
            return 8453
        if isinstance(chain, int):
            return chain
        key = str(chain).strip().lower().replace(" ", "")
        if key.isdigit():
            return int(key)
        if key not in CHAIN_ALIASES:
            raise ValueError(
                f"Unknown chain '{chain}'. Use solana, base, ethereum, bnb, robinhood, "
                "ink, hyperevm, elysium, arc or a chain id."
            )
        return CHAIN_ALIASES[key]

    @staticmethod
    def _amount_in(amount_in: str) -> str:
        value = str(amount_in).strip()
        if not value.isdigit() or int(value) == 0:
            raise ValueError(
                "amount_in must be a positive integer in the token's smallest unit."
            )
        return value

    @staticmethod
    def _mint(token: str, chain: Union[int, str]) -> str:
        token = token.strip()
        return WRAPPED_SOL if chain == "solana" and token.upper() == "SOL" else token

    def _quote_query(
        self,
        chain: Union[int, str],
        token_in: str,
        token_out: str,
        amount_in: str,
        slippage_bps: Optional[int],
    ) -> Dict[str, str]:
        if chain == "solana":
            query = {
                "chain": "solana",
                "inputMint": self._mint(token_in, chain),
                "outputMint": self._mint(token_out, chain),
                "amount": amount_in,
            }
        else:
            query = {
                "chainId": str(chain),
                "tokenIn": token_in,
                "tokenOut": token_out,
                "amountIn": amount_in,
            }
        if slippage_bps is not None:
            query["slippageBps"] = str(slippage_bps)
        return query

    def _headers(self) -> Dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["X-Helm-Key"] = self.api_key
        return headers

    def _request(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        response = httpx.request(
            method,
            f"{self.base_url}{path}",
            headers=self._headers(),
            timeout=self.timeout,
            **kwargs,
        )
        try:
            payload = response.json()
        except ValueError:
            raise RuntimeError(
                f"HelmSwap returned a non-JSON response ({response.status_code})"
            )
        if (
            response.status_code >= 400
            or not isinstance(payload, dict)
            or payload.get("ok") is False
        ):
            message = payload.get("error") if isinstance(payload, dict) else None
            raise RuntimeError(
                message or f"HelmSwap request failed ({response.status_code})"
            )
        return payload

    @staticmethod
    def _net_out(quote: Dict[str, Any]) -> str:
        inner: Dict[str, Any] = quote.get("quote") or {}
        ticket: Dict[str, Any] = quote.get("quoteTicket") or {}
        raw = (
            inner.get("netOutAmount")
            or quote.get("netOutAmount")
            or ticket.get("quotedOutNet")
        )
        if raw is None:
            raise RuntimeError("HelmSwap quote had no netOutAmount.")
        return str(raw)

    @classmethod
    def _min_out(cls, quote: Dict[str, Any]) -> str:
        inner: Dict[str, Any] = quote.get("quote") or {}
        return str(
            inner.get("minOutNet")
            or inner.get("minNetOutAmount")
            or cls._net_out(quote)
        )

    # -------------------------------------------------------------------- tools
    def get_swap_quote(
        self,
        token_in: str,
        token_out: str,
        amount_in: str,
        chain: str = "base",
        slippage_bps: Optional[int] = None,
    ) -> str:
        """
        Get a HelmSwap quote for swapping one token for another (exact input).

        Read-only: nothing is signed or sent.

        Args:
            token_in: Token to sell: a contract address or mint, or a native symbol (ETH, BNB, SOL, HYPE).
            token_out: Token to buy: a contract address or mint, or a native symbol.
            amount_in: Integer amount of token_in in its smallest unit (0.01 ETH is "10000000000000000").
            chain: solana, base, ethereum, bnb, robinhood, ink, hyperevm, elysium, arc, or a numeric EVM chain id. Default base.
            slippage_bps: Slippage tolerance in basis points. Defaults to the API default.

        Returns:
            JSON with the net output, the minimum output after slippage, the disclosed fee and the price impact.

        """
        try:
            parsed_chain = self._parse_chain(chain)
            amount = self._amount_in(amount_in)
            quote = self._request(
                "GET",
                "/api/v1/quote",
                params=self._quote_query(
                    parsed_chain, token_in, token_out, amount, slippage_bps
                ),
            )
            return json.dumps(
                {
                    "chain": parsed_chain,
                    "token_in": token_in,
                    "token_out": token_out,
                    "amount_in": amount,
                    "net_out_amount": self._net_out(quote),
                    "min_out_amount": self._min_out(quote),
                    "fee": quote.get("fee"),
                    "price_impact_pct": quote.get("priceImpactPct"),
                    "warnings": quote.get("warnings"),
                    "note": "Quote only. The user's wallet must sign any transaction built from it. HelmSwap never holds keys and never broadcasts.",
                }
            )
        except Exception as e:
            return f"Error getting HelmSwap quote: {e}"

    def build_swap_transaction(
        self,
        token_in: str,
        token_out: str,
        amount_in: str,
        recipient: str,
        chain: str = "base",
        slippage_bps: Optional[int] = None,
    ) -> str:
        """
        Build an unsigned HelmSwap swap transaction for the user's own wallet to review and sign.

        Quotes first, then returns the transaction. Nothing is signed or sent.

        Args:
            token_in: Token to sell: a contract address or mint, or a native symbol (ETH, BNB, SOL, HYPE).
            token_out: Token to buy: a contract address or mint, or a native symbol.
            amount_in: Integer amount of token_in in its smallest unit.
            recipient: The user's wallet address that will sign (0x address or Solana base58). Address only, never a private key.
            chain: solana, base, ethereum, bnb, robinhood, ink, hyperevm, elysium, arc, or a numeric EVM chain id. Default base.
            slippage_bps: Slippage tolerance in basis points. Defaults to the API default.

        Returns:
            JSON with the unsigned transaction (to, data, value, chainId on EVM; a base64 transaction on Solana) and any approvals.

        """
        try:
            if not recipient or not recipient.strip():
                raise ValueError("recipient (the signing wallet address) is required.")
            parsed_chain = self._parse_chain(chain)
            amount = self._amount_in(amount_in)
            if parsed_chain == "solana" and not self.api_key:
                raise ValueError(
                    "A free HelmSwap API key is required to build Solana transactions. "
                    "Create one at https://helmswap.com/developers."
                )
            if parsed_chain != "solana" and parsed_chain not in LIVE_EVM_CHAIN_IDS:
                raise ValueError(
                    f"Building a transaction is not available on chain {parsed_chain} (quote only)."
                )

            query = self._quote_query(
                parsed_chain, token_in, token_out, amount, slippage_bps
            )
            quote = self._request("GET", "/api/v1/quote", params=query)
            ticket = quote.get("quoteTicket")
            if not isinstance(ticket, dict):
                raise RuntimeError("HelmSwap quote had no quote ticket.")

            if parsed_chain == "solana":
                body: Dict[str, Any] = {
                    "chain": "solana",
                    "inputMint": query["inputMint"],
                    "outputMint": query["outputMint"],
                    "amount": query["amount"],
                }
            else:
                body = {
                    "chainId": parsed_chain,
                    "tokenIn": token_in,
                    "tokenOut": token_out,
                    "amountIn": amount,
                }
            body["recipient"] = recipient.strip()
            body["quoteTicket"] = ticket
            if slippage_bps is not None:
                body["slippageBps"] = slippage_bps

            built = self._request("POST", "/api/v1/build-tx", json=body)
            return json.dumps(
                {
                    "chain": parsed_chain,
                    "recipient": recipient.strip(),
                    "net_out_amount": self._net_out(quote),
                    "min_out_amount": self._min_out(quote),
                    "fee": built.get("fee") or quote.get("fee"),
                    "tx": built.get("tx"),
                    "approvals": built.get("approvals") or [],
                    "note": "Unsigned transaction. The recipient wallet reviews, signs and sends it. HelmSwap never holds keys and never broadcasts.",
                }
            )
        except Exception as e:
            return f"Error building HelmSwap transaction: {e}"
