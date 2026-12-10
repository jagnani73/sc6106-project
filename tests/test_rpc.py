"""FailoverProvider: public nodes that pruned history, lag or rate-limit must not fail a call that another
node can answer."""

import pytest
import requests

from app.rpc import FailoverProvider, retryable, rpc_urls

PRUNED = {"jsonrpc": "2.0", "id": 1, "error": {"code": 4444, "message": "pruned history unavailable"}}
REVERT = {"jsonrpc": "2.0", "id": 1, "error": {"code": 3, "message": "execution reverted", "data": "0x1234"}}
OK = {"jsonrpc": "2.0", "id": 1, "result": ["log"]}


class FakeNode:
    """Answers with the given responses in turn; an exception instance is raised instead of returned."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    def make_request(self, method, params):
        self.calls += 1
        answer = self.answers[min(self.calls, len(self.answers)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def is_connected(self, show_traceback=False):
        return True


def provider(*nodes, attempts=2):
    return FailoverProvider([], attempts_per_url=attempts, providers=list(nodes))


def test_a_pruned_history_refusal_moves_to_the_next_node():
    first, second = FakeNode(PRUNED), FakeNode(OK)
    assert provider(first, second).make_request("eth_getLogs", [{}]) == OK
    assert (first.calls, second.calls) == (2, 1)  # the first node was asked again before moving on


def test_a_load_balanced_node_is_asked_again_before_moving_on():
    node, spare = FakeNode(PRUNED, OK), FakeNode(OK)
    assert provider(node, spare).make_request("eth_getLogs", [{}]) == OK
    assert (node.calls, spare.calls) == (2, 0)


def test_network_errors_and_timeouts_move_to_the_next_node():
    first = FakeNode(requests.exceptions.ReadTimeout("slow"))
    second = FakeNode(requests.exceptions.ConnectionError("refused"))
    third = FakeNode(OK)
    assert provider(first, second, third).make_request("eth_blockNumber", []) == OK


def test_a_real_error_comes_back_at_once():
    first, second = FakeNode(REVERT), FakeNode(OK)
    assert provider(first, second).make_request("eth_call", [{}, "latest"]) == REVERT
    assert (first.calls, second.calls) == (1, 0)


def test_when_every_node_refuses_the_last_refusal_is_returned():
    assert provider(FakeNode(PRUNED), FakeNode(PRUNED)).make_request("eth_getLogs", [{}]) == PRUNED


def test_when_every_node_fails_the_last_exception_is_raised():
    with pytest.raises(requests.exceptions.ConnectionError):
        provider(FakeNode(requests.exceptions.ConnectionError("down"))).make_request("eth_blockNumber", [])


@pytest.mark.parametrize("error, expected", [
    ({"code": 4444, "message": "pruned history unavailable"}, True),
    ({"code": -32000, "message": "block range extends beyond current head block"}, True),
    ({"code": 429, "message": "Too Many Requests"}, True),
    ({"code": -32000, "message": "header not found"}, True),
    ({"code": 3, "message": "execution reverted"}, False),
    ({"code": -32602, "message": "invalid argument 0"}, False),
])
def test_which_errors_are_retried(error, expected):
    assert retryable(error) is expected


def test_rpc_url_lists():
    assert rpc_urls("https://a.example, https://b.example,,") == ["https://a.example", "https://b.example"]
    assert rpc_urls("https://only.example") == ["https://only.example"]
