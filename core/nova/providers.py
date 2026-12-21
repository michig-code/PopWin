"""Wer Nova antwortet: Gemini direkt über google-genai, alle anderen über core/ai_providers.py.

Der Verlauf bleibt wie bisher im Gemini-Format (google.genai.types.Content); ai_providers.ChatSession übersetzt ihn für
OpenAI, Claude, Grok und Co. Die Agent-Schleife sieht nur `Backend.step` und `Backend.add_results`.
Dazu kommen die geschätzten Kosten für die Statusleiste („0,03 € heute“).
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass
class Call:
    id: str
    name: str
    args: dict


@dataclass
class Step:
    """Eine Antwort des Modells: Text und vielleicht Werkzeug-Aufrufe."""
    text: str = ""
    calls: list[Call] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    model: str = ""


# --- Kosten -------------------------------------------------------------------------------------------
# Grobe Listenpreise in Euro je eine Million Tokens (Eingabe, Ausgabe). Nur eine Schätzung für die Statusleiste:
# Der erste passende Anfang zählt, sonst der Wert des Anbieters.
PRICES: tuple[tuple[str, float, float], ...] = (
    ("gemini-3.5-flash-lite", 0.09, 0.37), ("gemini-3.5-flash", 0.28, 2.3), ("gemini-3.6-flash", 0.28, 2.3),
    ("gemini-3-flash", 0.28, 2.3), ("gemini-3", 1.2, 9.2), ("gemini", 0.28, 2.3),
    ("gpt-5.4-mini", 0.23, 1.8), ("gpt-6-luna", 1.1, 9.0), ("gpt-6", 2.3, 18.0), ("gpt", 1.1, 9.0),
    ("claude-haiku", 0.92, 4.6), ("claude-sonnet", 2.8, 14.0), ("claude-opus", 4.6, 23.0), ("claude-fable", 4.6, 23.0),
    ("claude", 2.8, 14.0), ("grok", 2.8, 14.0), ("sonar-pro", 2.8, 14.0), ("sonar", 0.92, 0.92),
    ("mistral-small", 0.09, 0.28), ("mistral", 0.37, 1.8), ("deepseek", 0.26, 1.0), ("openrouter", 1.0, 5.0),
)


def price(model: str) -> tuple[float, float]:
    lowered = (model or "").lower()
    for prefix, cost_in, cost_out in PRICES:
        if lowered.startswith(prefix) or f"/{prefix}" in lowered:
            return cost_in, cost_out
    return 1.0, 5.0


def cost(model: str, tokens_in: int, tokens_out: int) -> float:
    cost_in, cost_out = price(model)
    return (tokens_in * cost_in + tokens_out * cost_out) / 1_000_000


class CostMeter:
    """Zählt die geschätzten Kosten pro Tag mit. Liegt als kleine JSON-Datei bei Novas Daten."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.days: dict[str, float] = {}
        try:
            self.days = {k: float(v) for k, v in json.loads(self.path.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError, AttributeError):
            pass

    def add(self, amount: float, day: date | None = None) -> float:
        key = (day or date.today()).isoformat()
        with self._lock:
            self.days[key] = self.days.get(key, 0.0) + max(0.0, amount)
            self.days = dict(sorted(self.days.items())[-60:])  # zwei Monate reichen
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(self.days), encoding="utf-8")
            except OSError:
                pass
            return self.days[key]

    def today(self, day: date | None = None) -> float:
        return self.days.get((day or date.today()).isoformat(), 0.0)


def euro(amount: float) -> str:
    """0,03 € – unter einem Cent mit drei Stellen, damit man überhaupt etwas sieht."""
    digits = 3 if 0 < amount < 0.01 else 2
    return f"{amount:.{digits}f} €".replace(".", ",")


# --- Backends -------------------------------------------------------------------------------------------
class Backend:
    """Ein Gespräch über mehrere Werkzeug-Runden. contents ist der gemeinsame Verlauf im Gemini-Format."""

    def __init__(self, contents: list, system: str, declarations: list[dict], models: list[str]):
        self.contents = contents
        self.system = system
        self.declarations = declarations
        self.models = list(models)

    def step(self, on_text, stopped) -> Step:  # pragma: no cover - je Anbieter
        raise NotImplementedError

    def add_results(self, results: list[tuple[Call, dict]], image: bytes | None) -> None:
        from google.genai import types
        parts = [types.Part(function_response=types.FunctionResponse(id=call.id, name=call.name, response=result))
                 for call, result in results]
        if image:
            parts.append(types.Part.from_bytes(data=image, mime_type="image/jpeg"))
        self.contents.append(types.Content(role="user", parts=parts))
        self._results(parts)

    def _results(self, parts: list) -> None:
        pass

    def add_user(self, text: str) -> None:
        """Ein Hinweis der Schleife an die KI (etwa „Grenze erreicht, mach weiter“)."""
        from google.genai import types
        self.contents.append(types.Content(role="user", parts=[types.Part(text=text)]))


def _try_chain(models: list[str], ask, should_try_next):
    """Probiert die Modellkette; das Modell, das antwortet, bleibt für den Rest der Aufgabe."""
    last: Exception | None = None
    for index, model in enumerate(models):
        started: list = []
        try:
            return ask(model, started), models[index:]
        except Exception as exc:
            last = exc
            log.info("Nova: Modell %s fällt aus: %s", model, str(exc)[:160])
            if started or not should_try_next(exc):
                break
    raise last or RuntimeError("Keine Modelle eingestellt")


class GeminiBackend(Backend):
    def __init__(self, key: str, contents: list, system: str, declarations: list[dict], models: list[str]):
        super().__init__(contents, system, declarations, models)
        from core.gemini_client import client_for
        from google.genai import types
        self.client = client_for(key)
        self.settings = types.GenerateContentConfig(system_instruction=system, tools=declarations or None)

    def step(self, on_text, stopped) -> Step:
        from core.gemini_client import should_try_next
        from google.genai import types

        def ask(model: str, started: list):
            parts, usage = [], None
            for chunk in self.client.models.generate_content_stream(model=model, contents=self.contents, config=self.settings):
                if stopped():
                    break
                usage = getattr(chunk, "usage_metadata", None) or usage
                content = chunk.candidates[0].content if chunk.candidates else None
                for part in (content.parts or []) if content else []:
                    parts.append(part)
                    started.append(True)
                    if part.text and not part.thought:
                        on_text(part.text)
            return parts, usage, model

        (parts, usage, model), self.models = _try_chain(self.models, ask, should_try_next)
        step = Step(model=model)
        if usage is not None:
            step.tokens_in = int(getattr(usage, "prompt_token_count", 0) or 0)
            step.tokens_out = int(getattr(usage, "candidates_token_count", 0) or 0) + int(
                getattr(usage, "thoughts_token_count", 0) or 0)
        step.text = "".join(part.text for part in parts if part.text and not part.thought)
        step.calls = [Call(part.function_call.id or f"call_{n}", part.function_call.name, dict(part.function_call.args or {}))
                      for n, part in enumerate(parts) if part.function_call]
        if parts:
            self.contents.append(types.Content(role="model", parts=parts))
        return step


class OtherBackend(Backend):
    """OpenAI, Claude, Grok, Mistral, DeepSeek, Perplexity und OpenRouter."""

    def __init__(self, provider, key: str, contents: list, system: str, declarations: list[dict], models: list[str]):
        super().__init__(contents, system, declarations if provider.tools else [], models)
        from core import ai_providers
        self.provider = provider
        self.session = ai_providers.ChatSession(provider, key, system, self.declarations, contents)

    def step(self, on_text, stopped) -> Step:
        from core.gemini_client import should_try_next
        from google.genai import types

        def ask(model: str, started: list):
            def show(chunk: str) -> None:
                started.append(True)
                on_text(chunk)
            return self.session.ask(model, show, stopped), model

        (reply, model), self.models = _try_chain(self.models, ask, should_try_next)
        parts = [types.Part(text=reply.text)] if reply.text else []
        parts += [types.Part(function_call=types.FunctionCall(id=call.id, name=call.name, args=call.args)) for call in reply.calls]
        if parts:
            self.contents.append(types.Content(role="model", parts=parts))
        self.session.add_reply(reply)
        return Step(reply.text, [Call(call.id, call.name, dict(call.args or {})) for call in reply.calls],
                    reply.tokens_in, reply.tokens_out, model)

    def _results(self, parts: list) -> None:
        self.session.add_results(parts)

    def add_user(self, text: str) -> None:
        super().add_user(text)
        api = self.provider.api
        if api == "anthropic":
            self.session.messages.append({"role": "user", "content": [{"type": "text", "text": text}]})
        elif api == "responses":
            self.session.messages.append({"role": "user", "content": [{"type": "input_text", "text": text}]})
        else:
            self.session.messages.append({"role": "user", "content": text})


def backend_for(provider, key: str, contents: list, system: str, declarations: list[dict], models: list[str]) -> Backend:
    if provider.api == "gemini":
        return GeminiBackend(key, contents, system, declarations, models)
    return OtherBackend(provider, key, contents, system, declarations, models)
