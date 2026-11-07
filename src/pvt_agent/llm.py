"""
Thin LLM client for OpenRouter, using the openai Python SDK.

Every model call in the project goes through `chat()`, which
  - picks the model for the role, from .env, unless one is passed:
      DEV_EXTRACTOR_MODEL  reads page images during development (default)
      EXTRACTOR_MODEL      reads page images in the final evaluation only
      AGENT_MODEL          runs the tool loop (must support tool calling)
      LABEL_CHECK_MODEL    Reader B of the double-read labels (scripts only)
    With model=None, a call that contains an image uses the extractor for
    the current mode (development unless set_final_mode(True), which
    scripts do for --final) and any other call uses AGENT_MODEL;
  - in development, falls back from DEV_EXTRACTOR_MODEL (a free,
    rate-limited model) to EXTRACTOR_MODEL when it keeps answering 429,
    and logs the switch; final mode never falls back (and with the
    frozen setup both are the same model, so development doesn't either);
  - asks for low reasoning effort by default, to keep the $25 key limit
    for output tokens that matter (OpenRouter ignores it for models that
    don't reason);
  - retries 429 and 5xx errors with exponential backoff (honouring
    Retry-After), and also OpenRouter errors returned inside a 200 body;
  - turns "this model can't do tools / images" errors into a
    ModelCapabilityError that names the model and the missing feature;
  - appends one JSON line per call to runs/llm_calls.jsonl: run id, model,
    tokens, cost (if OpenRouter returns it), latency, status. Prompts and
    replies are NOT in that shared log, which keeps it small and free of
    report text;
  - saves every raw reply (text, reasoning, tool calls) to the current
    run's replies.jsonl once a run has called set_reply_log(path) (the
    agent harness and the baselines do), so a failed or odd extraction can
    be read afterwards. Runs on test reports save test-report text there
    too: under the split rule those files are opened only by the final
    evaluation.

`image_message(png)` builds a user message with a page image as a base64
data URL, the format OpenRouter accepts for image input.

`print_balance()` prints what is left of the key's spending limit; every
script that makes paid calls calls it first.

Configuration (.env, see .env.example): OPENROUTER_API_KEY,
DEV_EXTRACTOR_MODEL, EXTRACTOR_MODEL, AGENT_MODEL, LABEL_CHECK_MODEL, and
optionally PVT_RUN_ID to name a run.
"""

from __future__ import annotations

import base64
import json
import os
import random
import re
import time
import uuid
import warnings
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import openai
import requests
from dotenv import load_dotenv
from openai import OpenAI

from pvt_agent.paths import ENV_PATH, RUNS_DIR

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
LOG_PATH = RUNS_DIR / "llm_calls.jsonl"

# HTTP statuses worth retrying: rate limit, timeouts, server-side errors.
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}
MAX_RETRIES = 5  # retries after the first attempt
BACKOFF_BASE_S = 2.0
BACKOFF_MAX_S = 60.0
# Free models have tight per-minute and per-day limits. After this many
# 429 retries the development extractor gives up and falls back, rather
# than spending minutes in backoff.
RATE_LIMIT_RETRIES_BEFORE_FALLBACK = 2
DEFAULT_REASONING_EFFORT = "low"

# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------


class LLMError(RuntimeError):
    """A model call failed for a reason that retrying won't fix."""


class LLMConfigError(LLMError):
    """.env is missing a key or a model name."""


class ModelCapabilityError(LLMError):
    """The chosen model can't do what the call needs (tools or images)."""

    def __init__(self, model: str, feature: str, detail: str = "") -> None:
        self.model, self.feature = model, feature
        msg = (f"Model {model!r} does not support {feature}. "
               f"Pick another model in .env.")
        super().__init__(f"{msg} (OpenRouter said: {detail})" if detail else msg)


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

_PLACEHOLDER = re.compile(r"your-|placeholder|^provider/|^<", re.IGNORECASE)


def env(name: str) -> str:
    """A required setting from the environment or .env, or LLMConfigError."""
    load_dotenv(ENV_PATH, override=False)  # real environment variables win
    value = os.getenv(name, "").strip()
    if not value or _PLACEHOLDER.search(value):
        raise LLMConfigError(f"Set {name} in {ENV_PATH.name} (see .env.example)")
    return value


_client: OpenAI | None = None


def get_client() -> OpenAI:
    """The shared OpenAI-SDK client pointed at OpenRouter.

    SDK-level retries are off (max_retries=0) because chat() does its own
    retrying, so every attempt is visible to it and logged once.
    """
    global _client
    if _client is None:
        _client = OpenAI(
            base_url=OPENROUTER_BASE_URL,
            api_key=env("OPENROUTER_API_KEY"),
            max_retries=0,
            timeout=180,
            default_headers={"X-Title": "pvt-agent"},  # app name on OpenRouter
        )
    return _client


# A run id groups the calls of one experiment in the log.
_run_id = os.getenv("PVT_RUN_ID") or (
    datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
)


def run_id() -> str:
    """The id that groups this process's calls in the log."""
    return _run_id


def set_run_id(value: str) -> None:
    """Name the current run, e.g. "baseline-direct-dev"."""
    global _run_id
    _run_id = value


# Development vs final evaluation. Only the final evaluation may spend
# money on EXTRACTOR_MODEL by default; development uses the free model.
_final_mode = False


_reply_log: Path | None = None


def set_reply_log(path: Path | None) -> None:
    """Save every raw reply from now on to `path` (JSON lines); None stops it."""
    global _reply_log
    _reply_log = path


def _save_reply(result: ChatResult) -> None:
    if _reply_log is None:
        return
    _write_log({"run_id": result.run_id, "call_id": result.call_id, "model": result.model,
                "finish_reason": result.finish_reason, "text": result.text,
                "reasoning": result.reasoning,
                "tool_calls": [{"name": c.name, "arguments": c.raw_arguments}
                               for c in result.tool_calls]}, _reply_log)


def set_final_mode(final: bool) -> None:
    """Use EXTRACTOR_MODEL (True, for --final) or DEV_EXTRACTOR_MODEL (False)."""
    global _final_mode
    _final_mode = final


def is_final_mode() -> bool:
    """True after set_final_mode(True)."""
    return _final_mode


def extractor_model() -> str:
    """The image-reading model for the current mode."""
    return env("EXTRACTOR_MODEL") if _final_mode else env("DEV_EXTRACTOR_MODEL")


# --------------------------------------------------------------------------
# Key balance (free endpoint, no tokens)
# --------------------------------------------------------------------------


def key_balance() -> dict[str, Any]:
    """The key's spending limit and usage, from OpenRouter's /key endpoint.

    Returns {"limit", "used", "remaining", "free_requests_remaining"} in
    USD (limit and remaining are None for a key without a limit).
    """
    resp = requests.get(f"{OPENROUTER_BASE_URL}/key", timeout=30,
                        headers={"Authorization": f"Bearer {env('OPENROUTER_API_KEY')}"})
    resp.raise_for_status()
    data = resp.json().get("data", {})
    free = data.get("free_model_daily_requests") or {}
    return {"limit": data.get("limit"), "used": data.get("usage"),
            "remaining": data.get("limit_remaining"),
            "free_requests_remaining": free.get("remaining")}


def print_balance() -> None:
    """Print the remaining balance; never fails the calling script."""
    try:
        b = key_balance()
    except (requests.RequestException, LLMConfigError, ValueError) as exc:
        print(f"OpenRouter balance: unavailable ({exc})")
        return
    if b["remaining"] is None:
        print(f"OpenRouter balance: no key limit; ${b['used']:.2f} used")
    else:
        print(f"OpenRouter balance: ${b['remaining']:.2f} left of ${b['limit']:.2f} "
              f"(${b['used']:.2f} used)")
    if b["free_requests_remaining"] is not None:
        print(f"  free-model requests left today: {b['free_requests_remaining']}")


# --------------------------------------------------------------------------
# Messages
# --------------------------------------------------------------------------


def image_part(png_path: str | Path) -> dict[str, Any]:
    """An image_url content part holding a PNG as a base64 data URL."""
    data = base64.b64encode(Path(png_path).read_bytes()).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}}


def image_message(png_path: str | Path, text: str | None = None, role: str = "user") -> dict[str, Any]:
    """A chat message with optional text followed by one page image."""
    content: list[dict[str, Any]] = []
    if text:
        content.append({"type": "text", "text": text})
    content.append(image_part(png_path))
    return {"role": role, "content": content}


def _count_images(messages: list[dict[str, Any]]) -> int:
    return sum(
        1 for m in messages if isinstance(m.get("content"), list)
        for part in m["content"] if isinstance(part, dict) and part.get("type") == "image_url"
    )


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------


@dataclass
class ToolCall:
    """One function call requested by the model."""

    id: str
    name: str
    arguments: dict[str, Any] | None  # None if the model sent invalid JSON
    raw_arguments: str


@dataclass
class ChatResult:
    """What chat() returns."""

    text: str | None
    tool_calls: list[ToolCall]
    model: str  # model actually used (OpenRouter may report a variant)
    finish_reason: str | None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None  # includes reasoning tokens
    reasoning_tokens: int | None = None
    reasoning: str | None = None  # reasoning text, if the model returns it
    cost: float | None = None  # USD, if OpenRouter reported it
    latency_s: float = 0.0
    call_id: str = ""
    run_id: str = ""
    raw: Any = field(default=None, repr=False)

    @property
    def truncated_empty(self) -> bool:
        """True if the token limit was hit before any answer was written.

        Reasoning models spend completion tokens on hidden reasoning first,
        so a small max_tokens can end the call with an empty reply.
        """
        return self.finish_reason == "length" and not self.text and not self.tool_calls

    def assistant_message(self) -> dict[str, Any]:
        """This reply as a message to append before sending tool results."""
        msg: dict[str, Any] = {"role": "assistant", "content": self.text}
        if self.tool_calls:
            msg["tool_calls"] = [
                {"id": c.id, "type": "function",
                 "function": {"name": c.name, "arguments": c.raw_arguments}}
                for c in self.tool_calls
            ]
        return msg


# --------------------------------------------------------------------------
# The call
# --------------------------------------------------------------------------


def chat(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    model: str | None = None,
    temperature: float = 0,
    *,
    max_tokens: int | None = None,
    tool_choice: str | dict[str, Any] | None = None,
    reasoning_effort: str | None = DEFAULT_REASONING_EFFORT,
    response_format: dict[str, Any] | None = None,
    fallback_model: str | None = None,
    max_retries: int = MAX_RETRIES,
    client: Any = None,
    log_path: Path | None = None,
    _fallback_from: str | None = None,
) -> ChatResult:
    """Send a chat completion request through OpenRouter.

    Args:
        messages: OpenAI-format messages (use image_message() for pages).
        tools: OpenAI-format tool definitions, or None.
        model: OpenRouter model id; None picks the extractor for the
            current mode for calls with images, else AGENT_MODEL. In
            development mode a None model also sets fallback_model to
            EXTRACTOR_MODEL.
        temperature: 0 by default, for repeatable extraction.
        max_tokens, tool_choice: passed through when given.
        reasoning_effort: "low" by default; None leaves it to the model.
        response_format: e.g. {"type": "json_object"}, passed through.
        fallback_model: model to switch to when this one keeps answering
            429 (after RATE_LIMIT_RETRIES_BEFORE_FALLBACK retries). The
            switch is logged and warned about.
        max_retries: retries for 429/5xx before giving up.
        client, log_path: for tests; default to the shared client and
            runs/llm_calls.jsonl.

    Returns:
        ChatResult with the reply text and any tool calls.

    Raises:
        ModelCapabilityError: the model can't take tools / images.
        LLMError: any other non-retryable failure, or retries exhausted.
    """
    n_images = _count_images(messages)
    if model is None:
        if n_images:
            model = extractor_model()
            if not _final_mode and fallback_model is None:
                fallback_model = env("EXTRACTOR_MODEL")
        else:
            model = env("AGENT_MODEL")
    if fallback_model == model or (_final_mode and n_images):
        # The final evaluation reads every page with one model: no fallback.
        fallback_model = None
    client = client or get_client()

    # Ask OpenRouter to include token counts and cost in `usage`.
    extra_body: dict[str, Any] = {"usage": {"include": True}}
    if reasoning_effort is not None:
        extra_body["reasoning"] = {"effort": reasoning_effort}
    request: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "extra_body": extra_body,
    }
    if tools:
        request["tools"] = tools
    if tool_choice is not None:
        request["tool_choice"] = tool_choice
    if max_tokens is not None:
        request["max_tokens"] = max_tokens
    if response_format is not None:
        request["response_format"] = response_format

    call_id = uuid.uuid4().hex[:12]
    log = {"run_id": run_id(), "call_id": call_id, "model": model,
           "n_messages": len(messages), "n_images": n_images,
           "n_tools": len(tools or [])}
    if _fallback_from:
        log["fallback_from"] = _fallback_from
    start = time.monotonic()

    def fall_back(exc: Exception, attempt: int) -> ChatResult:
        # The free development model is rate-limited: record that, then
        # repeat the same request on the fallback model.
        _write_log(log | _failure(exc, attempt, start) | {
            "status": "rate_limited_fallback", "fallback_to": fallback_model}, log_path)
        warnings.warn(f"{model} is rate-limited; falling back to {fallback_model}",
                      stacklevel=3)
        return chat(messages, tools, fallback_model, temperature, max_tokens=max_tokens,
                    tool_choice=tool_choice, reasoning_effort=reasoning_effort,
                    response_format=response_format, max_retries=max_retries, client=client, log_path=log_path,
                    _fallback_from=model)

    for attempt in range(max_retries + 1):
        try:
            response = client.chat.completions.create(**request)
            _raise_for_body_error(response, model, bool(tools), n_images > 0)
            result = _parse(response, model)
        except _Retryable as exc:
            if (fallback_model and exc.status == 429
                    and attempt >= RATE_LIMIT_RETRIES_BEFORE_FALLBACK):
                return fall_back(exc, attempt)
            if attempt < max_retries:
                time.sleep(_backoff(attempt, exc.retry_after))
                continue
            _write_log(log | _failure(exc, attempt, start), log_path)
            raise LLMError(f"{model}: gave up after {attempt + 1} attempts: {exc}") from exc
        except openai.APIStatusError as exc:
            if (fallback_model and exc.status_code == 429
                    and attempt >= RATE_LIMIT_RETRIES_BEFORE_FALLBACK):
                return fall_back(exc, attempt)
            if exc.status_code in RETRYABLE_STATUS and attempt < max_retries:
                time.sleep(_backoff(attempt, _retry_after(exc)))
                continue
            err = _capability_error(str(exc), model, bool(tools), n_images > 0) or LLMError(
                f"{model}: HTTP {exc.status_code}: {exc}")
            _write_log(log | _failure(err, attempt, start), log_path)
            raise err from exc
        except (openai.APIConnectionError, openai.APITimeoutError) as exc:
            if attempt < max_retries:
                time.sleep(_backoff(attempt, None))
                continue
            _write_log(log | _failure(exc, attempt, start), log_path)
            raise LLMError(f"{model}: connection failed: {exc}") from exc
        except LLMError as exc:  # capability / body errors, not retryable
            _write_log(log | _failure(exc, attempt, start), log_path)
            raise

        result.latency_s = round(time.monotonic() - start, 3)
        result.call_id, result.run_id = call_id, run_id()
        _write_log(log | {
            "status": "ok", "attempts": attempt + 1, "response_model": result.model,
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
            "reasoning_tokens": result.reasoning_tokens,
            "cost": result.cost, "latency_s": result.latency_s,
            "finish_reason": result.finish_reason,
            "truncated_empty": result.truncated_empty,
        }, log_path)
        _save_reply(result)
        if result.truncated_empty:
            warnings.warn(
                f"{model}: hit max_tokens={max_tokens} before writing an answer "
                f"({result.reasoning_tokens} reasoning tokens); raise max_tokens.",
                stacklevel=2)
        return result

    raise AssertionError("unreachable")  # the loop always returns or raises


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


class _Retryable(Exception):
    """An error OpenRouter returned inside an HTTP 200 body that is worth
    retrying (it does this when an upstream provider fails mid-request)."""

    def __init__(self, message: str, retry_after: float | None = None,
                 status: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after
        self.status = status


def _raise_for_body_error(response: Any, model: str, has_tools: bool, has_images: bool) -> None:
    """OpenRouter can answer 200 with {"error": {...}} and no choices."""
    error = getattr(response, "error", None)
    if error is None and getattr(response, "choices", None):
        return
    if error is None:
        raise _Retryable(f"{model}: empty response (no choices)")
    message = error.get("message", str(error)) if isinstance(error, dict) else str(error)
    code = error.get("code") if isinstance(error, dict) else None
    if isinstance(code, int) and code in RETRYABLE_STATUS:
        raise _Retryable(f"{model}: provider error {code}: {message}", status=code)
    raise _capability_error(message, model, has_tools, has_images) or LLMError(
        f"{model}: provider error {code}: {message}")


def _capability_error(message: str, model: str, has_tools: bool, has_images: bool) -> ModelCapabilityError | None:
    """Recognise "this model can't do X" messages.

    OpenRouter says e.g. "No endpoints found that support tool use" or
    "No endpoints found that support image input"; providers word it
    "does not support tools", "image input is not supported", etc.
    """
    m = message.lower()
    unsupported = re.search(r"support|not available|no endpoints|unsupported", m)
    if not unsupported:
        return None
    if has_tools and re.search(r"\btool|function call", m):
        return ModelCapabilityError(model, "tool calling", message)
    if has_images and re.search(r"image|vision|multimodal|modalit", m):
        return ModelCapabilityError(model, "image input", message)
    return None


def _parse(response: Any, requested_model: str) -> ChatResult:
    choice = response.choices[0]
    msg = choice.message
    calls = []
    for c in msg.tool_calls or []:
        raw = c.function.arguments or "{}"
        try:
            args = json.loads(raw)
        except json.JSONDecodeError:
            args = None  # the caller decides how to handle malformed JSON
        calls.append(ToolCall(c.id, c.function.name, args, raw))
    usage = getattr(response, "usage", None)
    details = getattr(usage, "completion_tokens_details", None)
    return ChatResult(
        text=msg.content,
        tool_calls=calls,
        model=getattr(response, "model", None) or requested_model,
        finish_reason=choice.finish_reason,
        prompt_tokens=getattr(usage, "prompt_tokens", None),
        completion_tokens=getattr(usage, "completion_tokens", None),
        reasoning_tokens=getattr(details, "reasoning_tokens", None),
        reasoning=getattr(msg, "reasoning", None),  # OpenRouter-only field
        cost=getattr(usage, "cost", None),  # OpenRouter-only field
        raw=response,
    )


def _retry_after(exc: openai.APIStatusError) -> float | None:
    try:
        return float(exc.response.headers.get("retry-after"))
    except (TypeError, ValueError, AttributeError):
        return None


def _backoff(attempt: int, retry_after: float | None) -> float:
    """Seconds to wait: Retry-After if given, else 2, 4, 8, ... with jitter."""
    if retry_after is not None:
        return min(retry_after, BACKOFF_MAX_S)
    delay = min(BACKOFF_BASE_S * 2 ** attempt, BACKOFF_MAX_S)
    return delay * random.uniform(0.8, 1.2)  # jitter spreads out retries


def _failure(exc: Exception, attempt: int, start: float) -> dict[str, Any]:
    return {"status": "error", "attempts": attempt + 1,
            "latency_s": round(time.monotonic() - start, 3),
            "error": f"{type(exc).__name__}: {exc}"[:500]}


def _write_log(entry: dict[str, Any], log_path: Path | None) -> None:
    path = log_path or LOG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry}
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


# --------------------------------------------------------------------------
# Model metadata (free endpoints, no tokens used)
# --------------------------------------------------------------------------


def model_capabilities(model: str) -> dict[str, Any]:
    """What OpenRouter's model list says a model can do.

    Returns {"id", "input_modalities", "supports_tools", "supports_images",
    "prompt_price", "completion_price"}. Raises LLMError if the id is unknown.
    """
    resp = requests.get(f"{OPENROUTER_BASE_URL}/models", timeout=30)
    resp.raise_for_status()
    for m in resp.json()["data"]:
        if m["id"] == model:
            modalities = m.get("architecture", {}).get("input_modalities", [])
            params = m.get("supported_parameters", [])
            pricing = m.get("pricing", {})
            return {
                "id": model,
                "input_modalities": modalities,
                "supports_tools": "tools" in params,
                "supports_images": "image" in modalities,
                "prompt_price": pricing.get("prompt"),
                "completion_price": pricing.get("completion"),
            }
    raise LLMError(f"{model!r} is not in OpenRouter's model list")
