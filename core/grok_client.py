"""Grok (xAI) als zweiter Anbieter für Novas Chat. Nur Standardbibliothek: HTTPS mit Stream (Server-Sent Events) an die
OpenAI-kompatible Schnittstelle von xAI. Novas Verlauf bleibt im Gemini-Format (`types.Content`); hier wird hin- und
zurückübersetzt, damit Werkzeuge, Freigaben und Verlauf unverändert weiterlaufen."""
from __future__ import annotations

import base64
import json
import logging
import urllib.error
import urllib.request

log = logging.getLogger(__name__)

URL = "https://api.x.ai/v1/chat/completions"
KEY_NAME = "grok_api_key"
DEFAULT_MODEL = "grok-4"
TIMEOUT_S = 120


def to_tools(declarations: list[dict]) -> list[dict]:
    """Novas Werkzeug-Deklarationen (Gemini) → Funktionen im OpenAI-Format; Typen klein („OBJECT“ → „object“)."""
    def lower(schema):
        if isinstance(schema, dict):
            return {key: (value.lower() if key == "type" and isinstance(value, str) else lower(value))
                    for key, value in schema.items()}
        if isinstance(schema, list):
            return [lower(item) for item in schema]
        return schema
    tools = []
    for group in declarations:
        for entry in group.get("function_declarations", []):
            function = {"name": entry["name"], "description": entry.get("description", "")}
            function["parameters"] = lower(entry.get("parameters") or {"type": "object", "properties": {}})
            tools.append({"type": "function", "function": function})
    return tools


def to_messages(contents: list, system: str) -> list[dict]:
    """Gemini-Verlauf → Chat-Nachrichten. Werkzeugaufrufe werden zu `tool_calls`, Antworten zu `role: tool`."""
    messages: list[dict] = [{"role": "system", "content": system}] if system else []
    for content in contents:
        texts, calls, images = [], [], []
        for part in content.parts or []:
            if getattr(part, "thought", False):
                continue
            if part.function_call:
                call = part.function_call
                calls.append({"id": call.id or call.name, "type": "function",
                              "function": {"name": call.name, "arguments": json.dumps(dict(call.args or {}), ensure_ascii=False)}})
            elif part.function_response:
                answer = part.function_response
                messages.append({"role": "tool", "tool_call_id": answer.id or answer.name,
                                 "content": json.dumps(answer.response, ensure_ascii=False, default=str)})
            elif part.inline_data:
                data = base64.b64encode(part.inline_data.data).decode()
                images.append({"type": "image_url", "image_url": {"url": f"data:{part.inline_data.mime_type};base64,{data}"}})
            elif part.text:
                texts.append(part.text)
        text = "".join(texts)
        if content.role == "model":
            if text or calls:
                message = {"role": "assistant", "content": text or None}
                if calls:
                    message["tool_calls"] = calls
                messages.append(message)
        elif images:  # Bilder (etwa ein Bildschirmfoto aus einem Werkzeug) als eigene Nutzer-Nachricht
            messages.append({"role": "user", "content": ([{"type": "text", "text": text}] if text else []) + images})
        elif text:
            messages.append({"role": "user", "content": text})
    return messages


def _request(key: str, body: dict):
    request = urllib.request.Request(URL, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        "Accept": "text/event-stream" if body.get("stream") else "application/json"})
    try:
        return urllib.request.urlopen(request, timeout=TIMEOUT_S)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        raise RuntimeError(f"Grok hat nicht geantwortet ({exc.code}): {detail}") from None


def read_stream(lines, on_text=None, cancelled=lambda: False) -> tuple[str, list[dict]]:
    """Wertet die SSE-Zeilen aus: (Text, Werkzeugaufrufe). Aufrufe kommen in Stücken und werden je Index gesammelt."""
    text, calls = "", {}
    for raw in lines:
        if cancelled():
            break
        line = (raw.decode(errors="replace") if isinstance(raw, bytes) else raw).strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        chunk = json.loads(data)
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content"):
                text += delta["content"]
                if on_text:
                    on_text(delta["content"])
            for piece in delta.get("tool_calls") or []:
                call = calls.setdefault(piece.get("index", 0), {"id": "", "name": "", "arguments": ""})
                function = piece.get("function") or {}
                call["id"] = piece.get("id") or call["id"]
                call["name"] += function.get("name") or ""
                call["arguments"] += function.get("arguments") or ""
    return text, [calls[index] for index in sorted(calls)]


def to_parts(text: str, calls: list[dict]) -> list:
    """Zurück ins Gemini-Format, damit NovaTurn wie gewohnt weitermacht."""
    from google.genai import types
    parts = [types.Part(text=text)] if text else []
    for call in calls:
        try:
            arguments = json.loads(call["arguments"] or "{}")
        except ValueError:
            arguments = {}
        parts.append(types.Part(function_call=types.FunctionCall(id=call["id"] or call["name"], name=call["name"],
                                                                 args=arguments)))
    return parts


def stream(key: str, model: str, contents: list, system: str, declarations: list[dict], on_text=None,
           cancelled=lambda: False) -> list:
    body = {"model": model, "stream": True, "messages": to_messages(contents, system)}
    tools = to_tools(declarations)
    if tools:
        body["tools"] = tools
    with _request(key, body) as response:
        text, calls = read_stream(response, on_text, cancelled)
    return to_parts(text, calls)


def generate(key: str, models: list[str], prompt: str, system: str) -> tuple[str, str]:
    """Ein einfacher Text ohne Werkzeuge (Zusammenfassen, Chat-Titel)."""
    model = models[0] if models else DEFAULT_MODEL
    body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    with _request(key, body) as response:
        reply = json.loads(response.read().decode())
    return (reply["choices"][0]["message"].get("content") or ""), model


# --- Stimme: Vorlesen (/v1/tts) und Gespräch (Realtime-WebSocket) ----------------------------------------------------
TTS_URL = "https://api.x.ai/v1/tts"
REALTIME_URL = "wss://api.x.ai/v1/realtime"
DEFAULT_VOICE = "eve"
DEFAULT_VOICE_MODEL = "grok-voice-latest"


def speak(key: str, text: str, voice: str, rate: int, stopped=lambda: False):
    """Liest einen Satz vor: liefert rohes PCM (16 Bit, mono) in Stücken, sobald es ankommt."""
    body = {"text": text, "voice_id": voice or DEFAULT_VOICE, "language": "auto", "optimize_streaming_latency": 1,
            "output_format": {"codec": "pcm", "sample_rate": rate}}
    request = urllib.request.Request(TTS_URL, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        response = urllib.request.urlopen(request, timeout=TIMEOUT_S)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Grok-Stimme nicht verfügbar ({exc.code}): {exc.read().decode(errors='replace')[:200]}") from None
    rest = b""
    with response:
        while not stopped():
            chunk = response.read(4800)
            if not chunk:
                break
            chunk, rest = rest + chunk, b""
            if len(chunk) % 2:  # nie ein halbes Sample abspielen
                chunk, rest = chunk[:-1], chunk[-1:]
            yield chunk


def realtime_tools(declarations: list[dict]) -> list[dict]:
    """Werkzeuge für das Gespräch: wie im Chat, nur flach („name“ direkt am Eintrag)."""
    return [{"type": "function", **tool["function"]} for tool in to_tools(declarations)]


def realtime_context(contents: list) -> list[dict]:
    """Bisheriger Text-Chat als Gesprächseinträge (nur Text, ohne Werkzeuge)."""
    items = []
    for message in to_messages(contents, ""):
        text = message.get("content")
        if message["role"] not in ("user", "assistant") or not isinstance(text, str) or not text:
            continue
        kind = "input_text" if message["role"] == "user" else "output_text"
        items.append({"type": "conversation.item.create",
                      "item": {"type": "message", "role": message["role"], "content": [{"type": kind, "text": text}]}})
    return items


def realtime_session(prompt: str, voice: str, tools: list[dict], rate_in: int, rate_out: int) -> dict:
    return {"type": "session.update", "session": {
        "voice": voice or DEFAULT_VOICE, "instructions": prompt, "turn_detection": {"type": "server_vad"},
        "tools": tools,
        "audio": {"input": {"format": {"type": "audio/pcm", "rate": rate_in}, "transcription": {"model": "grok-transcribe"}},
                  "output": {"format": {"type": "audio/pcm", "rate": rate_out}}}}}
