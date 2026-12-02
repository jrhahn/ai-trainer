"""Another OpenAI-compatible endpoint for the owner's key, and the response schema
sent as ``json_schema`` (ai-trainer-ops#349)."""

from unittest.mock import AsyncMock, MagicMock

import pytest

import services.llm as llm
from config import settings
from services.coach_schema import COACH_REPLY_SCHEMA


def _client_kwargs(monkeypatch, **provider_kwargs) -> dict:
    captured: dict = {}

    class FakeClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    import openai

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeClient)
    llm.OpenAIProvider(**provider_kwargs)
    return captured


def test_the_owner_key_goes_to_the_configured_endpoint(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "owner-key")
    monkeypatch.setattr(settings, "openai_base_url", "https://inference.example.eu/v1")
    kwargs = _client_kwargs(monkeypatch)
    assert kwargs["api_key"] == "owner-key"
    assert kwargs["base_url"] == "https://inference.example.eu/v1"


def test_an_athlete_key_never_leaves_for_another_host(monkeypatch):
    monkeypatch.setattr(settings, "openai_base_url", "https://inference.example.eu/v1")
    kwargs = _client_kwargs(monkeypatch, api_key="sk-athlete")
    assert kwargs["api_key"] == "sk-athlete"
    assert kwargs["base_url"] is None


def test_an_empty_athlete_key_counts_as_none(monkeypatch):
    # No key of the athlete's own: the owner's key is used, and goes where the
    # owner's key goes (review of #1359).
    monkeypatch.setattr(settings, "openai_api_key", "owner-key")
    monkeypatch.setattr(settings, "openai_base_url", "https://inference.example.eu/v1")
    kwargs = _client_kwargs(monkeypatch, api_key="")
    assert kwargs["api_key"] == "owner-key"
    assert kwargs["base_url"] == "https://inference.example.eu/v1"


def test_no_endpoint_configured_means_openai(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "owner-key")
    monkeypatch.setattr(settings, "openai_base_url", "")
    assert _client_kwargs(monkeypatch)["base_url"] is None


def _provider_with(create: AsyncMock) -> llm.OpenAIProvider:
    provider = llm.OpenAIProvider.__new__(llm.OpenAIProvider)
    client = MagicMock()
    client.chat.completions.create = create
    provider._client = client
    return provider


def _completion(text: str) -> MagicMock:
    choice = MagicMock()
    choice.message.content = text
    choice.finish_reason = "stop"
    completion = MagicMock()
    completion.choices = [choice]
    return completion


SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "reply": {"type": "STRING", "description": "What the coach says."},
        "days": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "date": {"type": "STRING", "format": "date"},
                    "minutes": {"type": "INTEGER"},
                },
                "propertyOrdering": ["minutes", "date"],
            },
        },
        "kind": {"type": "STRING", "enum": ["a", "b"], "nullable": True},
    },
    "required": ["reply"],
    "propertyOrdering": ["kind", "reply", "days"],
}


def test_a_gemini_schema_becomes_json_schema():
    out = llm.openai_json_schema(SCHEMA)
    assert out["type"] == "object"
    # Gemini's order is kept, as the order of the properties mapping.
    assert list(out["properties"]) == ["kind", "reply", "days"]
    # Nullable: null is a type, and, the values being listed, one of the values.
    assert out["properties"]["kind"] == {
        "type": ["string", "null"],
        "enum": ["a", "b", None],
    }
    assert out["properties"]["reply"]["description"] == "What the coach says."
    item = out["properties"]["days"]["items"]
    assert item["type"] == "object"
    assert list(item["properties"]) == ["minutes", "date"]
    assert item["properties"]["date"] == {"type": "string", "format": "date"}
    assert out["required"] == ["reply"]
    assert "propertyOrdering" not in str(out)


def test_properties_outside_the_ordering_keep_their_place_after_it():
    out = llm.openai_json_schema(
        {
            "type": "OBJECT",
            "properties": {"x": {"type": "STRING"}, "y": {"type": "STRING"}},
            "propertyOrdering": ["y"],
        }
    )
    assert list(out["properties"]) == ["y", "x"]


def test_the_coach_schema_converts_without_gemini_words():
    out = llm.openai_json_schema(COACH_REPLY_SCHEMA)
    text = str(out)
    assert "propertyOrdering" not in text
    assert "'OBJECT'" not in text and "'STRING'" not in text
    assert out["type"] == "object"


@pytest.mark.asyncio
async def test_the_schema_goes_out_as_json_schema_when_switched_on(monkeypatch):
    monkeypatch.setattr(settings, "openai_json_schema", True)
    create = AsyncMock(return_value=_completion('{"reply": "ok"}'))
    await _provider_with(create).chat(
        "system", "user", json_mode=True, response_schema=SCHEMA
    )
    fmt = create.call_args.kwargs["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is False
    assert fmt["json_schema"]["schema"] == llm.openai_json_schema(SCHEMA)


@pytest.mark.asyncio
async def test_chat_history_sends_the_schema_too(monkeypatch):
    monkeypatch.setattr(settings, "openai_json_schema", True)
    create = AsyncMock(return_value=_completion('{"reply": "ok"}'))
    await _provider_with(create).chat_history(
        "system",
        [{"role": "user", "content": "hi"}],
        json_mode=True,
        response_schema=SCHEMA,
    )
    assert create.call_args.kwargs["response_format"]["type"] == "json_schema"


@pytest.mark.asyncio
async def test_switched_off_the_schema_is_ignored_as_before(monkeypatch):
    monkeypatch.setattr(settings, "openai_json_schema", False)
    create = AsyncMock(return_value=_completion('{"reply": "ok"}'))
    await _provider_with(create).chat(
        "system", "user", json_mode=True, response_schema=SCHEMA
    )
    assert create.call_args.kwargs["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_no_json_mode_no_response_format(monkeypatch):
    monkeypatch.setattr(settings, "openai_json_schema", True)
    create = AsyncMock(return_value=_completion("plain"))
    await _provider_with(create).chat("system", "user", response_schema=SCHEMA)
    assert "response_format" not in create.call_args.kwargs
