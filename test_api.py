"""Offline checks for the Groq-backed support agent."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import app


@pytest.fixture
def agent(monkeypatch):
    instance = app.TriageAgent()
    monkeypatch.setattr(instance, "retrieve_docs", lambda query: [
        ("data/claude/login.md", "Reset your password.", 0.8)
    ])
    return instance


def test_empty_ticket():
    assert app.classify_support_ticket("  ")[0] == "Please enter a support ticket"


def test_retrieval_returns_article_text_without_subject():
    docs = app.TriageAgent().retrieve_docs("How do I start a new conversation in Claude?")
    assert any("Type your prompt" in text for _, text, _ in docs)
    assert all("source_url:" not in text for _, text, _ in docs)


@pytest.mark.parametrize("status, expected", [
    ("Replied", "Classified + Answered ✓"),
    ("Escalated", "Escalated"),
])
def test_groq_response(agent, monkeypatch, status, expected):
    monkeypatch.setenv("GROQ_API_KEY", "offline-test")
    provider = Mock()
    monkeypatch.setattr(app, "Groq", provider)
    create = provider.return_value.chat.completions.create
    reply = "Reset your password. " * 30
    body = json.dumps({"status": status, "response": reply, "product_area": "Login"})
    create.return_value = SimpleNamespace(choices=[SimpleNamespace(
        message=SimpleNamespace(content=body)
    )])
    result = app.classify_support_ticket("No reset email", "Login")
    expected_reply = reply.strip() if status == "Replied" else app.ESCALATION_REPLY
    assert result[:3] == (expected, "Login", expected_reply)
    params = create.call_args.kwargs
    assert params["model"] == app.MODEL
    assert params["response_format"] == {"type": "json_object"}
    assert "Login No reset email" in params["messages"][0]["content"]


def test_missing_key_routes_by_document(agent, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert agent.classify_ticket("Login")["product_area"] == "Claude"


def test_stolen_card_escalates_without_provider(agent, monkeypatch):
    provider = Mock()
    monkeypatch.setattr(app, "Groq", provider)
    result = agent.classify_ticket("My Visa card was stolen")
    assert result["status"] == "Escalated"
    assert result["response"] == app.ESCALATION_REPLY
    provider.assert_not_called()


def test_timeout_without_documents_escalates(agent, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "offline-test")
    monkeypatch.setattr(agent, "retrieve_docs", lambda query: [])
    provider = Mock()
    provider.return_value.chat.completions.create.side_effect = TimeoutError
    monkeypatch.setattr(app, "Groq", provider)
    assert agent.classify_ticket("Login")["status"] == "Escalated"
