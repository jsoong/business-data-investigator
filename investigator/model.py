"""The model's side of the conversation: one fixed set of settings, and three versions of the model.

Each version has a `mode` for the label and a `reply(request)` method, so the loop can't tell them apart.
"""

import os

import anthropic

from . import config
from .schemas import REPORT_SCHEMA, RUN_QUERY_TOOL


class ModelUnavailable(Exception):
    """An outage, a rate limit, a rejected key or no key. The message says which, on one line."""


class RequestRejected(Exception):
    """The API refused the request itself, so sending it again can't help."""


def build_request(system, messages):
    """Every call sends these settings. Only the messages grow."""
    return {
        "model": config.MODEL_ID,
        "max_tokens": config.MAX_TOKENS,
        "system": system,
        "messages": list(messages),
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
            return self.connect().messages.create(**request).to_dict(mode="json")
        except anthropic.APIError as error:
            raise _translate(error) from error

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
        super().__init__(exchange["reply"] if "reply" in exchange else _saved_error(exchange["error"]) for exchange in exchanges)


def _saved_error(error):
    kinds = {kind.__name__: kind for kind in (ModelUnavailable, RequestRejected)}
    return kinds[error["type"]](error["message"])


def _translate(error):
    detail = " ".join((getattr(error, "api_message", None) or error.message).split())
    status = getattr(error, "status_code", None)
    if isinstance(error, anthropic.APITimeoutError):
        return ModelUnavailable(f"The API timed out. Each try waits up to {config.API_TIMEOUT_SECONDS} seconds.")
    if isinstance(error, anthropic.APIConnectionError):
        return ModelUnavailable("The API couldn't be reached. Check the network connection.")
    if status is None or status < 400:
        return ModelUnavailable(f"The API sent a reply that couldn't be read: {detail}")
    if status in (401, 403):
        return ModelUnavailable(f"The API key was rejected ({status}): {detail}")
    if status == 402:
        return ModelUnavailable(f"The API account has a billing problem ({status}): {detail}")
    if status == 429:
        return ModelUnavailable(f"The API's rate limit was reached ({status}): {detail}")
    if status in (408, 409) or status >= 500:  # the SDK has already retried these
        return ModelUnavailable(f"The API is having an outage ({status}): {detail}")
    return RequestRejected(f"The API rejected the request ({status}): {detail}")
