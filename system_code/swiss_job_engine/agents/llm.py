"""Thin wrapper over the Anthropic SDK used by every agent.

Handles what all agents need: settings-driven model choice, prompt caching of the stable system
prompt, a disk cache for identical requests, token and cost logging per call, and refusal /
truncation errors. Prompts live in system_agent_instructions/, never inline.
"""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import yaml

from swiss_job_engine.database import queries as db
from swiss_job_engine.paths import AGENT_INSTRUCTIONS_DIR, DATABASE_PATH, PROFILE_DIR

# USD per million tokens: (input, output, cache read, cache write)
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-sonnet-5-5": (2.00, 10.00, 0.20, 2.50),
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
}
_SERVER_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}


class LLMError(RuntimeError):
    pass


def settings() -> dict:
    return yaml.safe_load((AGENT_INSTRUCTIONS_DIR / "settings.yaml").read_text(encoding="utf-8"))


def prompt(name: str) -> str:
    return (AGENT_INSTRUCTIONS_DIR / f"{name}.md").read_text(encoding="utf-8")


GERMAN_STYLE_GUIDE = PROFILE_DIR / "german_style_guide.md"  # private: corrections from native speakers


def language_guide(language: str | None) -> str:
    """Extra instructions for writing or checking German: the candidate's own style guide and glossary,
    appended to the system prompt whenever the document is German (empty otherwise)."""
    if language != "de" or not GERMAN_STYLE_GUIDE.exists():
        return ""
    return ("\n\n# German style guide (from native-speaker corrections; follow it, it overrides general habits)\n\n"
            + GERMAN_STYLE_GUIDE.read_text(encoding="utf-8"))


def obj(**properties: Any) -> dict:
    """Strict JSON-schema object: every property required, no extras."""
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def arr(items: dict) -> dict:
    return {"type": "array", "items": items}


STR = {"type": "string"}
INT = {"type": "integer"}
BOOL = {"type": "boolean"}


def profile_for_llm(profile: dict) -> str:
    """The profile as sent to the API: contact details, salary floor and reference data removed."""
    p = copy.deepcopy(profile)
    for key in ("evidence", "references", "references_and_letters", "open_questions", "privacy_rules"):
        p.pop(key, None)
    for key in ("phone", "email", "address", "date_of_birth", "links", "legal_names_seen", "place_of_birth"):
        p.get("identity", {}).pop(key, None)
    p.get("targets", {}).pop("salary_chf", None)
    p.get("targets", {}).get("location", {}).pop("home", None)
    return yaml.safe_dump(p, allow_unicode=True, sort_keys=False, width=10000)


def cost_usd(model: str, input_tokens: int, output_tokens: int, cache_read: int, cache_write: int) -> float:
    i, o, r, w = PRICES.get(model, (0, 0, 0, 0))
    return (input_tokens * i + output_tokens * o + cache_read * r + cache_write * w) / 1_000_000


class LLM:
    def __init__(self, conn: sqlite3.Connection, agent: str, client: Any = None) -> None:
        self.conn, self.agent = conn, agent
        self._client = client
        self.cfg = settings()
        self.cache_dir: Path = DATABASE_PATH.parent / "llm_cache"
        self.spent_usd = 0.0

    @property
    def client(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic()
        return self._client

    def _cached(self, key: dict) -> tuple[Path, Any]:
        digest = hashlib.sha256(json.dumps(key, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:32]
        path = self.cache_dir / f"{digest}.json"
        if path.exists():
            return path, json.loads(path.read_text(encoding="utf-8"))["value"]
        return path, None

    def _store(self, path: Path, value: Any) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"value": value}, ensure_ascii=False), encoding="utf-8")

    def _log(self, model: str, usage: Any) -> None:
        tokens = {f: getattr(usage, f, 0) or 0 for f in
                  ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}
        self.spent_usd += cost_usd(model, *tokens.values())
        now = db.utcnow()
        self.conn.execute(
            "INSERT INTO runs (agent, started_at, finished_at, model, input_tokens, output_tokens, cache_read_tokens,"
            " cache_write_tokens, items_processed, status) VALUES (?,?,?,?,?,?,?,?,1,'ok')",
            (self.agent, now, now, model, *tokens.values()),
        )
        self.conn.commit()

    def _send(self, model: str, **kwargs: Any) -> Any:
        if model in _SERVER_FALLBACK_MODELS:  # safety-classifier declines are re-run server side
            return self.client.beta.messages.create(
                model=model, betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
        return self.client.messages.create(model=model, **kwargs)

    def _complete(self, tier: str, system: str, messages: list, max_tokens: int, tools: list | None = None,
                  output_format: dict | None = None) -> Any:
        model = self.cfg["models"][tier]
        output_config: dict = {"effort": self.cfg["effort"][tier]}
        if output_format:
            output_config["format"] = output_format
        kwargs: dict = {
            "max_tokens": max_tokens,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": messages,
            "output_config": output_config,
        }
        if tools:
            kwargs["tools"] = tools
        for _ in range(6):  # server-side tool loops can pause; resume them, bounded
            response = self._send(model, **kwargs)
            self._log(model, response.usage)
            if response.stop_reason == "refusal":
                raise LLMError(f"{self.agent}: the model declined this request")
            if response.stop_reason == "max_tokens":
                raise LLMError(f"{self.agent}: response cut off at max_tokens={max_tokens}")
            if response.stop_reason != "pause_turn":
                return response
            kwargs["messages"] = messages + [{"role": "assistant", "content": response.content}]
        raise LLMError(f"{self.agent}: web search did not finish")

    @staticmethod
    def _text(response: Any) -> str:
        """The final answer: with web search, text before the last search is the model thinking aloud."""
        blocks = list(response.content)
        last_tool = max((i for i, b in enumerate(blocks) if b.type != "text" and b.type != "thinking"), default=-1)
        return "".join(b.text for b in blocks[last_tool + 1:] if b.type == "text").strip()

    def json(self, tier: str, system: str, user: str, schema: dict, max_tokens: int = 16000) -> dict:
        key = {"model": self.cfg["models"][tier], "system": system, "user": user, "schema": schema}
        path, hit = self._cached(key)
        if hit is not None:
            return hit
        response = self._complete(tier, system, [{"role": "user", "content": user}], max_tokens,
                                  output_format={"type": "json_schema", "schema": schema})
        value = json.loads(self._text(response))
        self._store(path, value)
        return value

    def text(self, tier: str, system: str, user: str, web_search: int = 0, blocked_domains: list[str] | None = None,
             max_tokens: int = 16000) -> str:
        key = {"model": self.cfg["models"][tier], "system": system, "user": user, "web": web_search}
        path, hit = self._cached(key)
        if hit is not None:
            return hit
        tools = None
        if web_search:
            tool = {"type": "web_search_20260209", "name": "web_search", "max_uses": web_search}
            if blocked_domains:
                tool["blocked_domains"] = blocked_domains
            tools = [tool]
        value = self._text(self._complete(tier, system, [{"role": "user", "content": user}], max_tokens, tools=tools))
        self._store(path, value)
        return value


def spend_summary(conn: sqlite3.Connection) -> list[dict]:
    """Cost per agent and model, from the runs table."""
    rows = conn.execute(
        "SELECT agent, model, COUNT(*) calls, SUM(input_tokens) i, SUM(output_tokens) o, SUM(cache_read_tokens) r,"
        " SUM(cache_write_tokens) w FROM runs WHERE model IS NOT NULL GROUP BY agent, model ORDER BY agent").fetchall()
    return [{"agent": r["agent"], "model": r["model"], "calls": r["calls"], "input": r["i"], "output": r["o"],
             "cached": r["r"], "usd": round(cost_usd(r["model"], r["i"], r["o"], r["r"], r["w"]), 4)} for r in rows]
