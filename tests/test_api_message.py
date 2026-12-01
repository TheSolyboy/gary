from types import SimpleNamespace

from gary.providers.anthropic import _api_message


def test_the_api_sentence_is_shown_not_the_whole_body():
    body = {
        "type": "error",
        "error": {"type": "invalid_request_error", "message": "Claude Code 2.1.7 is too old."},
    }
    exc = SimpleNamespace(body=body, message="Error code: 400 - {'type': 'error', ...}")
    assert _api_message(exc) == "Claude Code 2.1.7 is too old."


def test_without_a_json_body_the_sdk_message_is_kept():
    assert _api_message(SimpleNamespace(body=None, message="boom")) == "boom"
