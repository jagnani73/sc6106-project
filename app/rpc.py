"""A JSON-RPC provider that fails over between several nodes.

Free public Sepolia endpoints balance each request across backends that differ: some have pruned old block
history and refuse eth_getLogs for it ("pruned history unavailable", code 4444), some lag the head, and all
rate-limit. The log scan needs history back to the deployment block, so one refusal must not fail a sync.
FailoverProvider tries each URL in turn, a few times each, and returns the first answer that is not such a
refusal. A real error, such as a revert, comes back from the first node at once.
"""

from __future__ import annotations

import logging

from web3 import HTTPProvider
from web3.providers import BaseProvider

log = logging.getLogger(__name__)

# Errors that another attempt, or another node, may not give: history pruned (EIP-4444), rate limits, and
# nodes that are behind the head that another node reported.
RETRYABLE_CODES = {4444, 429, -32005}
RETRYABLE_TEXT = ("pruned history", "history unavailable", "rate limit", "too many requests", "beyond current head",
                  "header not found", "unknown block", "missing trie node", "timeout", "temporarily unavailable")


def retryable(error) -> bool:
    if not isinstance(error, dict):
        return True
    message = str(error.get("message", "")).lower()
    return error.get("code") in RETRYABLE_CODES or any(text in message for text in RETRYABLE_TEXT)


def rpc_urls(value: str) -> list[str]:
    """RPC_URL may list several nodes, separated by commas, in order of preference."""
    return [url.strip() for url in value.split(",") if url.strip()]


class FailoverProvider(BaseProvider):
    def __init__(self, urls: list[str], timeout: float = 20, attempts_per_url: int = 2, providers=None):
        super().__init__()
        if not urls and not providers:
            raise ValueError("FailoverProvider needs at least one RPC URL")
        self.urls = list(urls)
        self.providers = providers or [HTTPProvider(url, request_kwargs={"timeout": timeout}) for url in urls]
        self.attempts = attempts_per_url

    def make_request(self, method, params):
        last_response, last_exc = None, None
        for index, provider in enumerate(self.providers):
            for _ in range(self.attempts):
                try:
                    response = provider.make_request(method, params)
                except Exception as exc:  # network errors, HTTP 429/5xx and timeouts: try again or move on
                    last_exc = exc
                    continue
                error = response.get("error") if isinstance(response, dict) else None
                if error and retryable(error):
                    last_response = response
                    continue
                if index or last_response is not None or last_exc is not None:
                    log.info("rpc %s answered by node %d after %r", method, index,
                             (last_response or {}).get("error") or last_exc)
                return response
        if last_response is not None:
            return last_response  # every node refused: web3 raises the last refusal as Web3RPCError
        raise last_exc

    def is_connected(self, show_traceback: bool = False) -> bool:
        return any(provider.is_connected(show_traceback) for provider in self.providers)
