"""KI-Anbieter für Suche und Nova: Gemini, OpenAI, Claude, Grok, Perplexity, Mistral, DeepSeek und OpenRouter.

Gemini läuft wie bisher über google-genai (core/gemini_client.py). Alle anderen sprechen PopWin direkt über HTTP an,
mit urllib aus der Standardbibliothek: So braucht kein Anbieter ein weiteres Paket, auch nicht in einem Update-Paket.
Drei Schnittstellen decken alle ab:
- "responses": OpenAI und xAI (Grok), /v1/responses
- "chat": OpenAI-kompatibles /chat/completions (Perplexity, Mistral, DeepSeek, OpenRouter)
- "anthropic": Claude, /v1/messages

Nova führt ihren Verlauf weiter als google-genai-Inhalte (types.Content). `ChatSession` übersetzt ihn zu Beginn einer
Antwort in das Format des Anbieters und hängt danach die Schritte dieser Antwort in dessen eigenem Format an.
"""
from __future__ import annotations

import base64
import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

TIMEOUT_S = 45
MAX_TOKENS = {"search": 4096, "nova": 16000}
ANTHROPIC_VERSION = "2023-06-01"
ANTHROPIC_FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Bei Ablehnung aus Sicherheitsgründen springt die API selbst auf ein passendes Modell (nur diese Familien können das)
ANTHROPIC_FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5")
ANTHROPIC_EFFORT = {"search": "low", "nova": "medium"}
GEMINI = "gemini"


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    api: str  # gemini, responses, chat, anthropic
    base: str
    key_user: str  # Name im Windows-Anmeldespeicher
    key_page: str
    search: str  # Standard-Modellkette für die Suche
    nova: str  # Standard-Modellkette für Nova
    tools: bool = True  # kann Werkzeuge benutzen; sonst plaudert Nova nur
    vision: bool = True  # versteht Bildschirmfotos


PROVIDERS: dict[str, Provider] = {p.id: p for p in (
    Provider(GEMINI, "Gemini", "gemini", "", "gemini_api_key", "https://aistudio.google.com/apikey", "", ""),
    Provider("openai", "OpenAI", "responses", "https://api.openai.com/v1", "openai_api_key",
             "https://platform.openai.com/api-keys", "gpt-6-luna,gpt-5.4-mini", "gpt-6.2-sol,gpt-6-luna,gpt-5.4-mini"),
    Provider("anthropic", "Claude", "anthropic", "https://api.anthropic.com/v1", "anthropic_api_key",
             "https://console.anthropic.com/settings/keys", "claude-haiku-5-5",
             "claude-opus-5-5,claude-sonnet-5-5,claude-haiku-5-5"),
    Provider("xai", "Grok", "responses", "https://api.x.ai/v1", "xai_api_key", "https://console.x.ai",
             "grok-4.3,grok-4.7", "grok-4.7,grok-4.3"),
    Provider("perplexity", "Perplexity", "chat", "https://api.perplexity.ai", "perplexity_api_key",
             "https://www.perplexity.ai/account/api/keys", "sonar,sonar-pro", "sonar-pro,sonar", tools=False, vision=False),
    Provider("mistral", "Mistral", "chat", "https://api.mistral.ai/v1", "mistral_api_key",
             "https://console.mistral.ai/api-keys", "mistral-small-latest", "mistral-medium-latest,mistral-small-latest"),
    Provider("deepseek", "DeepSeek", "chat", "https://api.deepseek.com/v1", "deepseek_api_key",
             "https://platform.deepseek.com/api_keys", "deepseek-chat", "deepseek-chat", vision=False),
    Provider("openrouter", "OpenRouter", "chat", "https://openrouter.ai/api/v1", "openrouter_api_key",
             "https://openrouter.ai/settings/keys", "openrouter/auto", "openrouter/auto"),
)}


def provider(provider_id: str) -> Provider:
    return PROVIDERS.get(provider_id or GEMINI, PROVIDERS[GEMINI])


def names() -> dict[str, str]:
    return {p.id: p.name for p in PROVIDERS.values()}


def default_models() -> dict:
    """Für config DEFAULTS: ai.models.<anbieter>.search/nova. Gemini behält seine bisherigen Einstellungen."""
    return {p.id: {"search": p.search, "nova": p.nova} for p in PROVIDERS.values() if p.api != "gemini"}


def chosen(config, kind: str) -> Provider:
    """kind: "search" (Suche, Pläne, KI-Fragen in den Einstellungen) oder "nova"."""
    return provider(config.get(f"ai.{kind}_provider", GEMINI))


def key_for(config, p: Provider) -> str:
    return config.api_key(p.key_user)


def models_for(config, p: Provider, kind: str) -> list[str]:
    if p.api == "gemini":
        text = config.get("launcher.search_models" if kind == "search" else "nova.models", "")
    else:
        text = config.get(f"ai.models.{p.id}.{kind}", "") or getattr(p, kind)
    return [model.strip() for model in text.split(",") if model.strip()]


def search_setup(config) -> tuple[Provider, str, list[str]]:
    """Anbieter, Key und Modellkette für PopWin allgemein: Suche, Explorer, Terminal, Leistung prüfen und mehr."""
    p = chosen(config, "search")
    return p, key_for(config, p), models_for(config, p, "search")


def repair_setup(config) -> tuple[Provider, str, list[str]]:
    """Fehleranalyse fehlgeschlagener Aufgaben: bei Gemini die eigene Reparatur-Kette, sonst die allgemeine."""
    p, key, models = search_setup(config)
    if p.api == "gemini":
        models = [m.strip() for m in config.get("launcher.repair_models", "").split(",") if m.strip()] or models
    return p, key, models


# --- Fehler -------------------------------------------------------------------------------------
class ProviderError(RuntimeError):
    def __init__(self, provider_name: str, message: str, try_next: bool = False, bad_key: bool = False,
                 plain: bool = False):
        super().__init__(message)
        self.provider = provider_name
        self.plain = plain
        self.try_next = try_next
        self.bad_key = bad_key


def _http_error(p: Provider, status: int, body: str) -> ProviderError:
    text = body[:400]
    try:
        data = json.loads(body)
        error = data.get("error") if isinstance(data, dict) else None
        if isinstance(error, dict):
            text = str(error.get("message") or text)
        elif isinstance(error, str):
            text = error
    except ValueError:
        pass
    bad_key = status == 401 or (status in (400, 403) and "api key" in text.lower() and "invalid" in text.lower())
    try_next = not bad_key and (status in (403, 404, 408, 409, 429) or status >= 500
                                or (status in (400, 422) and "model" in text.lower()))
    return ProviderError(p.name, f"{status}: {text}", try_next, bad_key)


def _post(p: Provider, key: str, path: str, body: dict, extra_headers: dict | None = None):
    """Öffnet die Anfrage; die Antwort wird als Stream Zeile für Zeile gelesen."""
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream", "User-Agent": "PopWin"}
    if p.api == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION})
    else:
        headers["Authorization"] = f"Bearer {key}"
    if p.id == "openrouter":
        headers["X-Title"] = "PopWin"
    headers.update(extra_headers or {})
    request = urllib.request.Request(p.base + path, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        return urllib.request.urlopen(request, timeout=TIMEOUT_S)
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:
            detail = str(exc)
        raise _http_error(p, exc.code, detail) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProviderError(p.name, f"nicht erreichbar: {getattr(exc, 'reason', exc)}", try_next=True) from None


def sse_events(lines) -> "iter[tuple[str, dict]]":
    """Server-Sent Events: (Ereignisname, Daten) für jede vollständige Meldung."""
    event, data = "", []
    for raw in lines:
        line = raw.decode("utf-8", "replace").rstrip("\r\n") if isinstance(raw, bytes) else raw.rstrip("\r\n")
        if not line:
            if data:
                payload = "\n".join(data)
                if payload.strip() == "[DONE]":
                    return
                try:
                    yield event, json.loads(payload)
                except ValueError:
                    pass
            event, data = "", []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    if data and "\n".join(data).strip() != "[DONE]":
        try:
            yield event, json.loads("\n".join(data))
        except ValueError:
            pass


# --- Werkzeuge und Verlauf übersetzen -------------------------------------------------------------
def json_schema(schema: dict) -> dict:
    """Gemini schreibt Typen groß ("STRING"), JSON-Schema klein."""
    result = {}
    for key, value in (schema or {}).items():
        if key == "type" and isinstance(value, str):
            result[key] = value.lower()
        elif key == "properties" and isinstance(value, dict):
            result[key] = {name: json_schema(sub) for name, sub in value.items()}
        elif key == "items" and isinstance(value, dict):
            result[key] = json_schema(value)
        else:
            result[key] = value
    result.setdefault("type", "object")
    if result["type"] == "object":
        result.setdefault("properties", {})
    return result


def tool_specs(declarations: list[dict]) -> list[dict]:
    """[{name, description, parameters}] aus nova_tools.declarations()."""
    specs = []
    for group in declarations or []:
        for entry in group.get("function_declarations", []):
            specs.append({"name": entry["name"], "description": entry.get("description", ""),
                          "parameters": json_schema(entry.get("parameters") or {})})
    return specs


@dataclass
class Call:
    """Wie google.genai.types.FunctionCall: id, name, args."""
    id: str
    name: str
    args: dict


@dataclass
class Reply:
    text: str = ""
    calls: list[Call] = field(default_factory=list)
    native: list = field(default_factory=list)  # was danach im Format des Anbieters in den Verlauf kommt
    stop: str = ""
    tokens_in: int = 0  # verbrauchte Tokens, soweit der Anbieter sie meldet (Kosten in der Nova-Statusleiste)
    tokens_out: int = 0


def _usage(reply: "Reply", usage: dict | None, prompt: str, completion: str) -> None:
    if isinstance(usage, dict):
        reply.tokens_in = int(usage.get(prompt) or reply.tokens_in or 0)
        reply.tokens_out = int(usage.get(completion) or reply.tokens_out or 0)


def _image_b64(part) -> str:
    return base64.b64encode(part.inline_data.data).decode("ascii")


def _flat(contents: list) -> list[tuple[str, list]]:
    """(Rolle, Teile) mit einheitlichen Kennungen für Werkzeug-Aufrufe; Gemini vergibt oft keine."""
    result, pending, counter = [], [], 0
    for content in contents:
        items = []
        for part in content.parts or []:
            if getattr(part, "thought", None):
                continue
            if part.function_call:
                counter += 1
                call_id = part.function_call.id or f"call_{counter}"
                pending.append((part.function_call.name, call_id))
                items.append(("call", Call(call_id, part.function_call.name, dict(part.function_call.args or {}))))
            elif part.function_response:
                response = part.function_response
                call_id = response.id
                if not call_id:
                    match = next((entry for entry in pending if entry[0] == response.name), None) or (pending[0] if pending else None)
                    call_id = match[1] if match else f"call_{counter}"
                pending = [entry for entry in pending if entry[1] != call_id]
                items.append(("result", (call_id, response.name, response.response or {})))
            elif part.inline_data and part.inline_data.data and (part.inline_data.mime_type or "").startswith("image/"):
                items.append(("image", (part.inline_data.mime_type, _image_b64(part))))
            elif part.text:
                items.append(("text", part.text))
        if items:
            result.append(("assistant" if content.role == "model" else "user", items))
    return result


def _result_text(result) -> str:
    return json.dumps(result, ensure_ascii=False, default=str)


def to_chat(contents: list, system: str, p: Provider) -> list[dict]:
    """OpenAI /chat/completions. Ohne Werkzeuge (Perplexity) bleiben nur Texte, streng abwechselnd."""
    messages = [{"role": "system", "content": system}] if system else []
    for role, items in _flat(contents):
        texts = [value for kind, value in items if kind == "text"]
        if role == "assistant":
            calls = [value for kind, value in items if kind == "call"] if p.tools else []
            message = {"role": "assistant", "content": "\n\n".join(texts) or None}
            if calls:
                message["tool_calls"] = [{"id": c.id, "type": "function", "function": {
                    "name": c.name, "arguments": json.dumps(c.args, ensure_ascii=False)}} for c in calls]
            if message["content"] or calls:
                messages.append(message)
            continue
        if p.tools:
            for kind, value in items:
                if kind == "result":
                    messages.append({"role": "tool", "tool_call_id": value[0], "content": _result_text(value[2])})
        images = [value for kind, value in items if kind == "image"] if p.vision else []
        if images:
            parts = [{"type": "text", "text": text} for text in texts]
            parts += [{"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}} for mime, data in images]
            messages.append({"role": "user", "content": parts})
        elif texts:
            messages.append({"role": "user", "content": "\n\n".join(texts)})
    return messages if p.tools else _alternate(messages)


def _alternate(messages: list[dict]) -> list[dict]:
    """Perplexity verlangt: System, dann abwechselnd Host und KI, beginnend mit dem Host."""
    result: list[dict] = []
    for message in messages:
        if message["role"] == "system":
            result.append(message)
            continue
        if not any(m["role"] != "system" for m in result) and message["role"] != "user":
            continue
        if result and result[-1]["role"] == message["role"]:
            result[-1] = {"role": message["role"], "content": f"{result[-1]['content']}\n\n{message['content']}"}
        else:
            result.append(dict(message))
    return result


def to_responses(contents: list) -> list[dict]:
    """OpenAI/xAI /v1/responses: Eingabe-Elemente."""
    items: list[dict] = []
    for role, parts in _flat(contents):
        if role == "assistant":
            text = "\n\n".join(value for kind, value in parts if kind == "text")
            if text:
                items.append({"role": "assistant", "content": text})
            for kind, value in parts:
                if kind == "call":
                    items.append({"type": "function_call", "call_id": value.id, "name": value.name,
                                  "arguments": json.dumps(value.args, ensure_ascii=False)})
            continue
        for kind, value in parts:
            if kind == "result":
                items.append({"type": "function_call_output", "call_id": value[0], "output": _result_text(value[2])})
        content = [{"type": "input_text", "text": value} for kind, value in parts if kind == "text"]
        content += [{"type": "input_image", "image_url": f"data:{value[0]};base64,{value[1]}"}
                    for kind, value in parts if kind == "image"]
        if content:
            items.append({"role": "user", "content": content})
    return items


def to_anthropic(contents: list) -> list[dict]:
    """Claude /v1/messages: Werkzeug-Ergebnisse stehen vorn in der nächsten Nachricht des Hosts."""
    messages: list[dict] = []
    for role, parts in _flat(contents):
        blocks = []
        if role == "assistant":
            for kind, value in parts:
                if kind == "text" and value.strip():
                    blocks.append({"type": "text", "text": value})
                elif kind == "call":
                    blocks.append({"type": "tool_use", "id": value.id, "name": value.name, "input": value.args})
        else:
            blocks += [{"type": "tool_result", "tool_use_id": value[0], "content": _result_text(value[2])}
                       for kind, value in parts if kind == "result"]
            blocks += [{"type": "image", "source": {"type": "base64", "media_type": value[0], "data": value[1]}}
                       for kind, value in parts if kind == "image"]
            blocks += [{"type": "text", "text": value} for kind, value in parts if kind == "text" and value.strip()]
        if not blocks:
            continue
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"] += blocks
        else:
            messages.append({"role": role, "content": blocks})
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    return messages


# --- Anfragen ------------------------------------------------------------------------------------
def _tools_for(p: Provider, specs: list[dict]) -> list[dict]:
    if not specs or not p.tools:
        return []
    if p.api == "anthropic":
        return [{"name": s["name"], "description": s["description"], "input_schema": s["parameters"],
                 "eager_input_streaming": True} for s in specs]
    if p.api == "responses":
        return [{"type": "function", "name": s["name"], "description": s["description"], "parameters": s["parameters"]}
                for s in specs]
    return [{"type": "function", "function": s} for s in specs]


def _parse_args(text: str) -> dict | None:
    try:
        value = json.loads(text or "{}")
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _bad_args(name: str) -> dict:
    return {"_invalid": f"Die Argumente für {name} kamen unvollständig an (INVALID_JSON)."}


def stream_chat(p: Provider, key: str, model: str, messages: list[dict], tools: list[dict], on_text, stopped) -> Reply:
    body = {"model": model, "messages": messages, "stream": True}
    if tools:
        body["tools"] = tools
    reply, pending = Reply(), {}
    with _post(p, key, "/chat/completions", body) as response:
        for _event, data in sse_events(response):
            if stopped():
                break
            if data.get("error"):
                raise _http_error(p, 500, json.dumps(data))
            _usage(reply, data.get("usage"), "prompt_tokens", "completion_tokens")
            for choice in data.get("choices") or []:
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    reply.text += delta["content"]
                    on_text(delta["content"])
                for call in delta.get("tool_calls") or []:
                    slot = pending.setdefault(call.get("index", len(pending)), {"id": "", "name": "", "arguments": ""})
                    function = call.get("function") or {}
                    slot["id"] = call.get("id") or slot["id"]
                    slot["name"] += function.get("name") or ""
                    slot["arguments"] += function.get("arguments") or ""
                if choice.get("finish_reason"):
                    reply.stop = choice["finish_reason"]
    message = {"role": "assistant", "content": reply.text or None}
    if pending:
        calls = []
        for index in sorted(pending):
            slot = pending[index]
            slot["id"] = slot["id"] or f"call_{index}"
            args = _parse_args(slot["arguments"])
            reply.calls.append(Call(slot["id"], slot["name"], args if args is not None else _bad_args(slot["name"])))
            calls.append({"id": slot["id"], "type": "function", "function": {"name": slot["name"], "arguments": slot["arguments"] or "{}"}})
        message["tool_calls"] = calls
    if reply.text or pending:
        reply.native = [message]
    return reply


def stream_responses(p: Provider, key: str, model: str, system: str, items: list[dict], tools: list[dict], on_text,
                     stopped) -> Reply:
    body = {"model": model, "input": items, "stream": True, "store": False}
    if system:
        body["instructions"] = system
    if tools:
        body["tools"] = tools
    reply = Reply()
    with _post(p, key, "/responses", body) as response:
        for event, data in sse_events(response):
            if stopped():
                break
            kind = data.get("type") or event
            if kind == "response.output_text.delta" and data.get("delta"):
                reply.text += data["delta"]
                on_text(data["delta"])
            elif kind == "response.output_item.done":
                item = data.get("item") or {}
                if item.get("type") == "function_call":
                    args = _parse_args(item.get("arguments", ""))
                    call_id = item.get("call_id") or item.get("id") or f"call_{len(reply.calls) + 1}"
                    reply.calls.append(Call(call_id, item.get("name", ""), args if args is not None else _bad_args(item.get("name", ""))))
                    reply.native.append({"type": "function_call", "call_id": call_id, "name": item.get("name", ""),
                                         "arguments": item.get("arguments") or "{}"})
            elif kind in ("response.failed", "error", "response.error"):
                error = (data.get("response") or {}).get("error") or data.get("error") or data
                raise _http_error(p, 500, json.dumps({"error": error}))
            elif kind == "response.completed":
                reply.stop = "completed"
                _usage(reply, (data.get("response") or {}).get("usage"), "input_tokens", "output_tokens")
    if reply.text:
        reply.native.insert(0, {"role": "assistant", "content": reply.text})
    return reply


def stream_anthropic(p: Provider, key: str, model: str, system: str, messages: list[dict], tools: list[dict], on_text,
                     stopped, kind: str = "nova") -> Reply:
    body = {"model": model, "max_tokens": MAX_TOKENS[kind], "messages": messages, "stream": True,
            "output_config": {"effort": ANTHROPIC_EFFORT[kind]}}
    headers = {}
    if model.startswith(ANTHROPIC_FALLBACK_MODELS):
        body["fallbacks"] = "default"
        headers["anthropic-beta"] = ANTHROPIC_FALLBACK_BETA
    if system:
        body["system"] = system
    if tools:
        body["tools"] = tools
    reply, blocks, partial = Reply(), [], {}
    with _post(p, key, "/messages", body, headers) as response:
        for event, data in sse_events(response):
            if stopped():
                break
            kind_ = data.get("type") or event
            if kind_ == "content_block_start":
                block = dict(data.get("content_block") or {})
                blocks.append(block)
                partial[len(blocks) - 1] = ""
            elif kind_ == "content_block_delta" and blocks:
                index = data.get("index", len(blocks) - 1)
                block = blocks[index] if index < len(blocks) else blocks[-1]
                delta = data.get("delta") or {}
                if delta.get("type") == "text_delta":
                    block["text"] = block.get("text", "") + delta.get("text", "")
                    reply.text += delta.get("text", "")
                    on_text(delta.get("text", ""))
                elif delta.get("type") == "input_json_delta":
                    partial[index] = partial.get(index, "") + delta.get("partial_json", "")
                elif delta.get("type") == "thinking_delta":
                    block["thinking"] = block.get("thinking", "") + delta.get("thinking", "")
                elif delta.get("type") == "signature_delta":
                    block["signature"] = block.get("signature", "") + delta.get("signature", "")
            elif kind_ == "message_start":
                _usage(reply, (data.get("message") or {}).get("usage"), "input_tokens", "output_tokens")
            elif kind_ == "message_delta":
                reply.stop = (data.get("delta") or {}).get("stop_reason") or reply.stop
                _usage(reply, data.get("usage"), "input_tokens", "output_tokens")
            elif kind_ == "error":
                raise _http_error(p, 529 if "overloaded" in json.dumps(data) else 500, json.dumps(data))
    complete = reply.stop != "max_tokens"
    for index, block in enumerate(blocks):
        if block.get("type") == "tool_use":
            args = _parse_args(partial.get(index, "")) if partial.get(index) else dict(block.get("input") or {})
            block["input"] = args if args is not None else {}
            if complete:
                reply.calls.append(Call(block.get("id", f"call_{index}"), block.get("name", ""),
                                        args if args is not None else _bad_args(block.get("name", ""))))
    if not complete:  # abgeschnittene Werkzeug-Aufrufe laufen nicht; die Antwort endet hier
        blocks = [block for block in blocks if block.get("type") != "tool_use"]
    blocks = _echo_blocks(blocks)
    if blocks:
        reply.native = [{"role": "assistant", "content": blocks}]
    if reply.stop == "refusal" and not reply.text:
        raise ProviderError(p.name, "Claude hat diese Anfrage abgelehnt.", plain=True)
    return reply


def _echo_blocks(blocks: list[dict]) -> list[dict]:
    """Was wieder an Claude geht: Nach einem Modellwechsel (fallback-Block) entfallen Denk- und Werkzeugblöcke davor."""
    last = max((index for index, block in enumerate(blocks) if block.get("type") == "fallback"), default=-1)
    result = []
    for index, block in enumerate(blocks):
        if index < last and block.get("type") in ("thinking", "redacted_thinking", "tool_use"):
            continue
        if block.get("type") == "text" and not block.get("text"):
            continue
        result.append(block)
    return result


# --- Für die Suche: eine Frage, eine Antwort -----------------------------------------------------
def _one_shot(p: Provider, key: str, model: str, prompt: str, system: str, on_text, stopped, kind: str) -> str:
    if p.api == "anthropic":
        messages = [{"role": "user", "content": [{"type": "text", "text": prompt}]}]
        return stream_anthropic(p, key, model, system, messages, [], on_text, stopped, kind).text
    if p.api == "responses":
        items = [{"role": "user", "content": [{"type": "input_text", "text": prompt}]}]
        return stream_responses(p, key, model, system, items, [], on_text, stopped).text
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    return stream_chat(p, key, model, messages, [], on_text, stopped).text


def generate(p: Provider, key: str, models: list[str], prompt: str, system: str, kind: str = "search",
             on_text=None, on_model=None, stopped=lambda: False) -> tuple[str, str]:
    """Probiert die Kette der Reihe nach und gibt (Text, Modell) des ersten Erfolgs zurück."""
    last: Exception | None = None
    for model in models:
        started = []

        def text(chunk: str, model=model) -> None:
            if not started and on_model:
                on_model(model)
            started.append(True)
            if on_text:
                on_text(chunk)
        try:
            return _one_shot(p, key, model, prompt, system, text, stopped, kind), model
        except ProviderError as exc:
            last = exc
            log.info("%s: Modell %s fällt aus: %s", p.name, model, str(exc)[:160])
            if started or not exc.try_next:
                break
    raise last or ProviderError(p.name, "Keine Modelle eingestellt")


# --- Für Nova: ein Gespräch mit Werkzeugen -------------------------------------------------------
class ChatSession:
    """Eine Antwort von Nova bei einem anderen Anbieter als Gemini, samt ihrer Werkzeug-Runden."""

    def __init__(self, p: Provider, key: str, system: str, declarations: list[dict], contents: list):
        self.p, self.key, self.system = p, key, system
        self.tools = _tools_for(p, tool_specs(declarations))
        if p.api == "anthropic":
            self.messages = to_anthropic(contents)
        elif p.api == "responses":
            self.messages = to_responses(contents)
        else:
            self.messages = to_chat(contents, system, p)

    def ask(self, model: str, on_text, stopped) -> Reply:
        if self.p.api == "anthropic":
            return stream_anthropic(self.p, self.key, model, self.system, self.messages, self.tools, on_text, stopped)
        if self.p.api == "responses":
            return stream_responses(self.p, self.key, model, self.system, self.messages, self.tools, on_text, stopped)
        return stream_chat(self.p, self.key, model, self.messages, self.tools, on_text, stopped)

    def add_reply(self, reply: Reply) -> None:
        self.messages += reply.native

    def add_results(self, parts: list) -> None:
        """Die Teile, die NovaTurn._use_tool liefert: Werkzeug-Antworten und vielleicht ein Bildschirmfoto."""
        results, images = [], []
        for part in parts:
            if part.function_response:
                results.append((part.function_response.id or "", part.function_response.name,
                                part.function_response.response or {}))
            elif part.inline_data and part.inline_data.data:
                images.append((part.inline_data.mime_type or "image/jpeg", _image_b64(part)))
        images = images if self.p.vision else []
        if self.p.api == "anthropic":
            blocks = [{"type": "tool_result", "tool_use_id": call_id, "content": _result_text(result)}
                      for call_id, _name, result in results]
            blocks += [{"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}} for mime, data in images]
            if blocks:
                self.messages.append({"role": "user", "content": blocks})
        elif self.p.api == "responses":
            self.messages += [{"type": "function_call_output", "call_id": call_id, "output": _result_text(result)}
                              for call_id, _name, result in results]
            if images:
                self.messages.append({"role": "user", "content": [{"type": "input_text", "text": "Bildschirmfoto zum Werkzeug-Ergebnis:"}] + [
                    {"type": "input_image", "image_url": f"data:{mime};base64,{data}"} for mime, data in images]})
        else:
            self.messages += [{"role": "tool", "tool_call_id": call_id, "content": _result_text(result)}
                              for call_id, _name, result in results]
            if images:
                self.messages.append({"role": "user", "content": [{"type": "text", "text": "Bildschirmfoto zum Werkzeug-Ergebnis:"}] + [
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}} for mime, data in images]})
