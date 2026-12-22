"""The model's side of the conversation: one fixed set of settings, and three versions of the model.

Each version has a `mode` for the label and a `reply(request)` method, so the loop can't tell them apart.
"""

import json
import os

import anthropic

from . import config
from .schemas import REPORT_SCHEMA, RUN_QUERY_TOOL


class ModelUnavailable(Exception):
    """An outage, a rate limit, a rejected key or no key. The message says which, on one line."""


class RequestRejected(Exception):
    """The API refused the request itself, so sending it again can't help."""


ERRORS = {kind.__name__: kind for kind in (ModelUnavailable, RequestRejected)}  # a saved run keeps the name


def build_request(system, messages):
    """Every call sends these settings. Only the messages grow."""
    return {
        **{"model": config.MODEL_ID, "max_tokens": config.MAX_TOKENS, "system": system, "messages": list(messages)},
        "tools": [RUN_QUERY_TOOL],
        "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
        "output_config": {"effort": config.EFFORT, "format": {"type": "json_schema", "schema": REPORT_SCHEMA}},
    }


def last_text(reply):
    """The report is in the last text block. An earlier one can hold unfinished JSON."""
    texts = [block["text"] for block in reply["content"] if block["type"] == "text"]
    return texts[-1] if texts else ""


class LiveModel:
    """Sends each request to the API. Tests pass an `http_client` that fakes the network."""

    mode = "live"

    def __init__(self, http_client=None):
        self._http_client = http_client
        self._client = None

    def reply(self, request):
        """Return the API's reply as a plain dict that can be saved and sent back unchanged."""
        try:
            message = self.connect().messages.create(**request)
        except anthropic.APIError as error:
            raise _translate(error) from error
        except json.JSONDecodeError:
            message = None
        reply = message.to_dict(mode="json") if isinstance(message, anthropic.types.Message) else {}
        if not (reply.get("stop_reason") and isinstance(reply.get("content"), list)):  # such as a sign-in page from a proxy
            raise ModelUnavailable("Something answered in place of the API, or its reply was damaged.")
        return reply

    def connect(self):
        """The API client. Raises ModelUnavailable if there is no key."""
        key = os.environ.get(config.API_KEY_NAME, "").strip()
        if not key:  # without this, the SDK looks for other sign-ins, then raises a plain TypeError
            raise ModelUnavailable(f"No API key. Set {config.API_KEY_NAME} to ask a live question.")
        if self._client is None:
            self._client = anthropic.Anthropic(api_key=key, timeout=config.API_TIMEOUT_SECONDS, http_client=self._http_client)
        return self._client


class ScriptedModel:
    """Returns fixed replies in order, for tests and simulated runs. An item that is an error is raised."""

    mode = "simulated"

    def __init__(self, replies):
        self._replies = iter(replies)

    def reply(self, request):
        reply = next(self._replies, None) or ModelUnavailable("There are no more prepared replies.")
        if isinstance(reply, Exception):
            raise reply
        return reply


class ReplayModel(ScriptedModel):
    """Returns the replies of a saved run, and raises the error if a call failed."""

    mode = "replayed"

    def __init__(self, exchanges):
        super().__init__(exchange["reply"] if "reply" in exchange else ERRORS[exchange["error"]["type"]](exchange["error"]["message"]) for exchange in exchanges)


def _translate(error):
    """Say what went wrong in plain words. The SDK has already retried an outage and a rate limit."""
    detail = " ".join((getattr(error, "api_message", None) or error.message).split())
    status = getattr(error, "status_code", None) or 0
    if isinstance(error, anthropic.APITimeoutError):
        return ModelUnavailable(f"The API timed out. Each try waits up to {config.API_TIMEOUT_SECONDS} seconds.")
    if isinstance(error, anthropic.APIConnectionError):
        return ModelUnavailable("The API couldn't be reached. Check the network connection.")
    if status < 400:
        return ModelUnavailable(f"The API sent a reply that couldn't be read: {detail}")
    known = {401: "The API key was rejected", 402: "The API account has a billing problem", 403: "The API key was rejected", 429: "The API's rate limit was reached"}
    if status in known or status in (408, 409) or status >= 500:
        return ModelUnavailable(f"{known.get(status, 'The API is having an outage')} ({status}): {detail}")
    return RequestRejected(f"The API rejected the request ({status}): {detail}")
