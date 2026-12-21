# Nova ab 4.8: Aufbau

Die neue Nova ersetzt CopilotPlus und die alte Nova (nova_panel, nova_controller). Sie bleibt im Seitenpanel von PopWin
(mit der bisherigen Öffnen-Animation), sieht aus wie das CopilotPlus-Fenster und arbeitet wie Claude Code.

## Kern (`core/nova/`, ohne Oberfläche, testbar ohne Windows: `python -m unittest tests.test_nova_core`)

| Datei | Aufgabe |
|---|---|
| `agent.py` | Agent-Schleife: Modell → Werkzeuge → Ergebnis → weiter. Schritt- und Kostengrenze, Pause, STOPP |
| `tasks.py` | Aufgabenliste (Werkzeuge `task_plan`, `task_update`) |
| `permissions.py` | Freigabe-Modi `fragen`, `bearbeiten`, `auto`, Regeln pro Werkzeug, Arbeitsordner |
| `tools/` | Register: Art, Symbol und Karten-Text je Werkzeug; neue Werkzeuge `edit_file`, `delete_file`, `point_at` |
| `edits.py` | Diff, Sicherung, Rückgängig (Journal in `nova/data/sicherungen`) |
| `memory.py`, `history.py` | Gedächtnis und Chat-Verlauf |
| `providers.py` | Gemini direkt, alle anderen über `core/ai_providers.py`; Kostenschätzung |
| `session.py` | `Nova` (ctx.nova): verbindet alles mit PopWin über Qt-Signale |
| `voice/` | Taste halten, Vorlesen, Hörproben, Weckwort, Live-Gespräch |
| `pointer.py` | Hinzeigen (point_at) |

### Signale von `ctx.nova` (alle im Hauptthread)

| Signal | Daten |
|---|---|
| `busy_changed(bool)` | arbeitet Nova gerade? (STOPP-Knopf zeigen) |
| `user_message(str)` | Nachricht des Hosts (für die Blase) |
| `text(str)` | ein Stück von Novas Antwort (streamt) |
| `step(dict)` | Schritt-Karte: `id, name, icon, card, detail, state (wartet/laeuft/ok/fehler/abgelehnt), result, args`. Gleiche `id` = dieselbe Karte aktualisieren |
| `approval(dict)` | Freigabe: `number, step, name, icon, card, detail, dangerous, for_chat, change` (Kennung im Journal oder leer). Antwort: `ctx.nova.resolve(number, erlaubt, fuer_chat)` |
| `change(dict)` | Dateiänderung angewendet: `step, change, asked`. Diff über `ctx.nova.journal.get(change)` |
| `tasks_changed(dict)` | Aufgabenliste: `title, items[{text, state (offen/laeuft/erledigt/fehlgeschlagen/uebersprungen), note}]` |
| `limit(dict)` | Grenze erreicht: `number, steps, cost`. Weiter: `resolve(number, True)`, Schluss: `resolve(number, False)` |
| `paused(str)`, `resumed()` | Maus bewegt: Nova wartet. Weiter: `ctx.nova.resume()` |
| `cost_changed(float)` | geschätzte Kosten heute in Euro (`providers.euro()` formatiert) |
| `finished(dict)` | `stopped, error, answer` |
| `failed(str)` | Fehlermeldung (Key, Netz …) |
| `cleared()`, `history_changed()`, `summary_changed()`, `persona_changed()`, `mode_changed(str)` | wie gehabt |
| `point(int, int, str)` | Hinzeigen: Bildschirm-Pixel (physisch, wie mss) und Label |
| `heard(str)`, `stage(str)`, `listening(bool)` | Live-Gespräch |

### Methoden

`send(text)`, `ask(text)`, `abort()` (STOPP), `pause()`, `resume()`, `resolve(...)`, `mode()`, `set_mode(mode)`,
`cost_today()`, `undo_change(id)`, `undo_task()`, `journal`, `tasks`, `toolset`, `memory`, `log`, `artifacts`,
`connections`, `persona()`, `personas()`, `switch_persona(id)`, `new_chat()`, `open_chat(id)`, `rename_chat`, `pin_chat`,
`delete_chat`, `forget_all_chats()`, `provider()`, `api_key()`, `gemini_key()`, `save_key(key)`, `voice` (VoiceHub).

## Oberfläche (`ui/nova/`)

`panel.py` (NovaPanel, PopupPanel mit Slide-Animation wie bisher), `sidebar.py`, `statusbar.py`, `cards.py`, `orb.py`,
`pointer_orb.py`, je eine Datei pro Bereich (`page_history.py`, `page_memory.py`, `page_tools.py`, `page_personas.py`),
`style.py` (gemeinsame Farben: `palette(ctx)`).

Konfiguration (config `nova`): `approval_mode`, `tool_rules` {Werkzeug: erlauben/fragen/aus}, `work_folder`, `max_steps`,
`max_cost`, `look` (popwin oder Classic-Theme), dazu die bisherigen Schlüssel.
