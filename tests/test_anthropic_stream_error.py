"""An overload that arrives inside a stream (HTTP 200) must be retried like a 529."""

import anthropic
import httpx2 as httpx

from gary.providers.anthropic import _real_status
from gary.providers.base import ProviderError, retryable


def _err(status: int, body: object, message: str = "Overloaded") -> anthropic.APIStatusError:
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx.Response(status, request=request)
    return anthropic.APIStatusError(message, response=response, body=body)


def test_mid_stream_overload_is_a_529_and_retryable():
    exc = _err(
        200, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}
    )
    status = _real_status(exc)
    assert status == 529
    assert retryable(ProviderError("x", status=status))


def test_mid_stream_overload_without_a_body_is_known_by_its_message():
    assert _real_status(_err(200, None)) == 529


def test_real_http_statuses_are_kept():
    assert _real_status(_err(400, {"error": {"type": "invalid_request_error"}}, "bad")) == 400
    assert _real_status(_err(529, None)) == 529
