"""pvt_agent.llm without network: a fake client stands in for OpenRouter."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import openai
import pytest

from pvt_agent import llm

try:  # the openai SDK has used both names for its HTTP library
    import httpx2 as httpx
except ImportError:  # pragma: no cover
    import httpx  # type: ignore[no-redef]


# -- fakes -------------------------------------------------------------------


def completion(text: str | None = "hi", tool_calls: list | None = None, cost: float | None = 0.0012) -> NS:
    """Shape of an openai ChatCompletion, as far as llm._parse reads it."""
    return NS(
        model="vendor/model-x",
        choices=[NS(finish_reason="stop", message=NS(content=text, tool_calls=tool_calls))],
        usage=NS(prompt_tokens=11, completion_tokens=3, cost=cost),
    )


def status_error(cls: type, status: int, message: str, retry_after: str | None = None) -> Exception:
    headers = {"retry-after": retry_after} if retry_after else {}
    response = httpx.Response(status, headers=headers,
                              request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"))
    return cls(message, response=response, body=None)


class FakeClient:
    """Returns (or raises) the given outcomes in order; records requests."""

    def __init__(self, *outcomes: Any) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[dict] = []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **request: Any) -> Any:
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)


@pytest.fixture
def log(tmp_path: Path) -> Path:
    return tmp_path / "llm_calls.jsonl"


def log_lines(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines()]


TEXT = [{"role": "user", "content": "hello"}]

# -- tests -------------------------------------------------------------------


def test_text_reply_and_log_line(log: Path) -> None:
    client = FakeClient(completion("pong"))
    r = llm.chat(TEXT, model="m/agent", client=client, log_path=log)
    assert r.text == "pong" and r.tool_calls == []
    assert (r.prompt_tokens, r.completion_tokens, r.cost) == (11, 3, 0.0012)
    assert client.requests[0]["temperature"] == 0
    (entry,) = log_lines(log)
    assert entry["status"] == "ok" and entry["model"] == "m/agent"
    assert entry["response_model"] == "vendor/model-x"
    assert entry["cost"] == 0.0012 and entry["run_id"] == llm.run_id()
    assert "hello" not in json.dumps(entry)  # prompts are not logged


def test_empty_reply_at_token_limit_warns(log: Path) -> None:
    resp = completion(None)
    resp.choices[0].finish_reason = "length"
    resp.usage.completion_tokens_details = NS(reasoning_tokens=60)
    with pytest.warns(UserWarning, match="before writing an answer"):
        r = llm.chat(TEXT, model="m/reasoner", max_tokens=60,
                     client=FakeClient(resp), log_path=log)
    assert r.truncated_empty and r.reasoning_tokens == 60
    assert log_lines(log)[0]["truncated_empty"] is True


def test_tool_calls_parsed(log: Path) -> None:
    call = NS(id="c1", function=NS(name="search_pages", arguments='{"query": "viscosity", "k": 3}'))
    bad = NS(id="c2", function=NS(name="search_pages", arguments="{not json"))
    r = llm.chat(TEXT, tools=[{"type": "function"}], model="m/agent",
                 client=FakeClient(completion(None, [call, bad])), log_path=log)
    assert r.tool_calls[0].name == "search_pages"
    assert r.tool_calls[0].arguments == {"query": "viscosity", "k": 3}
    assert r.tool_calls[1].arguments is None  # malformed JSON kept as raw text
    msg = r.assistant_message()
    assert msg["tool_calls"][0]["function"]["arguments"] == '{"query": "viscosity", "k": 3}'


def test_retries_429_and_5xx_then_succeeds(log: Path) -> None:
    client = FakeClient(
        status_error(openai.RateLimitError, 429, "slow down", retry_after="1"),
        status_error(openai.InternalServerError, 502, "bad gateway"),
        completion("ok"),
    )
    r = llm.chat(TEXT, model="m/agent", client=client, log_path=log)
    assert r.text == "ok" and len(client.requests) == 3
    assert log_lines(log)[0]["attempts"] == 3


def test_retries_error_inside_200_body(log: Path) -> None:
    body_error = NS(error={"code": 503, "message": "upstream overloaded"}, choices=[])
    r = llm.chat(TEXT, model="m/agent", client=FakeClient(body_error, completion("ok")), log_path=log)
    assert r.text == "ok"


def test_gives_up_after_max_retries(log: Path) -> None:
    errors = [status_error(openai.RateLimitError, 429, "slow down") for _ in range(3)]
    with pytest.raises(llm.LLMError, match="gave up after 3 attempts|HTTP 429"):
        llm.chat(TEXT, model="m/agent", max_retries=2, client=FakeClient(*errors), log_path=log)
    assert log_lines(log)[0]["status"] == "error"


def test_no_retry_on_plain_400(log: Path) -> None:
    client = FakeClient(status_error(openai.BadRequestError, 400, "invalid temperature"))
    with pytest.raises(llm.LLMError, match="HTTP 400"):
        llm.chat(TEXT, model="m/agent", client=client, log_path=log)
    assert len(client.requests) == 1


def test_missing_tool_support_names_model_and_feature(log: Path) -> None:
    err = status_error(openai.NotFoundError, 404,
                       "No endpoints found that support tool use. Try disabling \"tools\".")
    with pytest.raises(llm.ModelCapabilityError) as info:
        llm.chat(TEXT, tools=[{"type": "function"}], model="m/no-tools",
                 client=FakeClient(err), log_path=log)
    assert info.value.model == "m/no-tools" and info.value.feature == "tool calling"
    assert "m/no-tools" in str(info.value)


def test_missing_image_support_names_model_and_feature(tmp_path: Path, log: Path) -> None:
    png = tmp_path / "p.png"
    png.write_bytes(b"\x89PNG fake")
    err = status_error(openai.NotFoundError, 404, "No endpoints found that support image input")
    with pytest.raises(llm.ModelCapabilityError, match="image input"):
        llm.chat([llm.image_message(png, "read this")], model="m/text-only",
                 client=FakeClient(err), log_path=log)


def test_image_message_is_base64_data_url(tmp_path: Path) -> None:
    png = tmp_path / "p.png"
    png.write_bytes(b"\x89PNG fake")
    msg = llm.image_message(png, "what is on this page?")
    text_part, image_part = msg["content"]
    assert text_part == {"type": "text", "text": "what is on this page?"}
    prefix, data = image_part["image_url"]["url"].split(",", 1)
    assert prefix == "data:image/png;base64"
    assert base64.b64decode(data) == png.read_bytes()


def test_model_defaults_by_role(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, log: Path) -> None:
    monkeypatch.setenv("EXTRACTOR_MODEL", "x/vision")
    monkeypatch.setenv("AGENT_MODEL", "x/agent")
    png = tmp_path / "p.png"
    png.write_bytes(b"\x89PNG fake")
    client = FakeClient(completion(), completion())
    llm.chat(TEXT, client=client, log_path=log)
    llm.chat([llm.image_message(png)], client=client, log_path=log)
    assert [r["model"] for r in client.requests] == ["x/agent", "x/vision"]


def test_placeholder_model_is_a_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_MODEL", "provider/tool-calling-model-id")
    with pytest.raises(llm.LLMConfigError, match="AGENT_MODEL"):
        llm.chat(TEXT, client=FakeClient())
