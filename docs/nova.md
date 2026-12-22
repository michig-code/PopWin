# Nova

Nova sitzt im Seitenpanel am Bildschirmrand und gleitet wie gewohnt herein. Seit 4.8 arbeitet sie wie ein Agent: Sie
plant eine Aufgabe, zeigt jeden Schritt, fragt nach Freigabe und zeigt jede Dateiänderung als Diff.

## Das Panel
- **Oben** eine schmale Zeile mit dem Orb in der Farbe der aktiven Persona. Er wabert mit der Stimme und zeigt, ob Nova bereit ist,
  nachdenkt, arbeitet, pausiert, zuhört oder spricht.
- **Links** die Seitenleiste, die du mit dem Menü (☰) oben links ein- und ausklappst: 💬 Chat, 🕘 Verlauf, 🧠 Gedächtnis,
  🔧 Werkzeuge und Rechte, 🎭 Personas und Look. Eingeklappt bekommt der Chat den ganzen Platz.
- **Unten** nur das Eingabefeld. Solange Nova arbeitet, erscheint darunter **STOPP** mit den Kosten. Modell, Mikrofon,
  Freigabe-Modus und Kosten heute stellst du in den Einstellungen unter Nova → Chat → Arbeiten ein.

## Arbeitsweise
- **Aufgabenliste:** Bei Aufgaben mit mehreren Schritten legt Nova eine Liste an und hakt sie live ab.
- **Schritt-Karten:** Jeder Werkzeug-Aufruf erscheint als Karte. Aufgeklappt zeigt sie Eingabe und Ergebnis.
- **Freigabe-Modi** (Einstellungen oder 🔧):
  - *Fragen:* Jede Aktion mit Nebenwirkung wird abgefragt.
  - *Bearbeiten erlaubt:* Dateien lesen und schreiben ohne Frage.
  - *Auto:* alles ohne Frage, außer PowerShell, Löschen und Überschreiben außerhalb des Arbeitsordners.
  Unter 🔧 lässt sich jedes Werkzeug einzeln auf „Immer erlauben“, „Immer fragen“ oder „Aus“ stellen. Überschreiben
  außerhalb des Arbeitsordners fragt auch bei „Bearbeiten erlaubt“.
- **Diff:** Jede Dateiänderung zeigt Vorher und Nachher mit Annehmen und Ablehnen. Vorher wird gesichert, deshalb macht
  „Rückgängig“ jede Änderung wieder weg, auch nach einem Neustart. Gelöschte Dateien landen in der Sicherung.
- **Lange Aufgaben:** Pro Aufgabe gibt es eine Grenze für Schritte und geschätzte Kosten. Ist sie erreicht, fragt Nova,
  ob sie weitermachen soll.
- **Not-Aus:** STOPP bricht sofort ab, auch eine laufende Antwort. Steuert Nova Maus und Tastatur und du bewegst die Maus
  selbst, pausiert sie; mit „Weiter“ macht sie dort weiter, wo sie war.
- **Hinzeigen:** Fragst du „Wo finde ich …?“, schaut Nova hin, eine leuchtende Kugel löst sich aus dem Orb, fliegt zur
  Stelle, umkreist sie mit einem kurzen Label und fliegt zurück. Ein Klick auf die Kugel oder STOPP bricht ab.

## Sprache
- **Taste halten** (F9, änderbar): Das Gesagte wächst live im Eingabefeld und geht beim Loslassen ab.
- **Weckwort** (Standard „Nova“, in den Einstellungen änderbar): erkennt ein kleines Offline-Modell ohne Tokens; erst danach hört die KI zu. Das Modell lädt PopWin
  beim Einschalten nach deiner Zustimmung.
- **Live-Gespräch:** Klick auf den Wellen-Knopf im Eingabefeld (oder 🎤 halten). Solange es läuft, steht dort „Anruf beenden“, ein Klick darauf beendet es. Flüssiges
  Hin und Her, du kannst Nova unterbrechen. Es nimmt den Live-Dienst des gewählten Anbieters,
  wo es keinen gibt, Gemini Live. Schaltest du „Nach der Antwort weiter zuhören“ aus, endet das Gespräch nach Novas
  Antwort. Ein Klick auf 🎤 im Gespräch schaltet das Mikro aus, der nächste wieder an. Ein kurzer Ton sagt dir, wann
  das Gespräch beginnt und endet, und jede Nachricht bekommt ihre eigene Blase.
- **Vorlesen:** Alle Stimmen aller Anbieter sind wählbar (Gemini, OpenAI, Grok samt neuer und eigener Grok-Stimmen, die PopWin bei xAI abfragt, und die Windows-Stimmen), egal welcher
  Anbieter antwortet. Nach der Einrichtung nimmt Nova einmal eine kurze Hörprobe jeder Stimme auf; danach kostet das
  Anhören im Stimmen-Raster nichts mehr.

## KI-Anbieter
Gemini, OpenAI, Claude, Grok, Perplexity, Mistral, DeepSeek und OpenRouter. Die Einrichtung fragt nach dem Anbieter und
seinem API-Key; beides lässt sich überspringen. Die Keys liegen im Windows-Anmeldespeicher.

## Bleibt
Schach, Artefakte, Verbindungen, Classic-Themes und die Persona-Datei. Daten aus CopilotPlus werden nicht übernommen.

Für Entwickler: [nova-architektur.md](nova-architektur.md).
