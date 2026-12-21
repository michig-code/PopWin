"""Die neue Nova (ab 4.8): arbeitet wie ein Agent. Sie plant, zeigt jeden Schritt, fragt nach Freigabe und zeigt
Dateiänderungen als Diff.

Der Kern hier kommt ohne Oberfläche aus, damit er sich ohne Windows und ohne Fenster testen lässt:

- agent.py: die Schleife aus Denken, Werkzeug und Ergebnis, mit Schritt- und Kostengrenze, Pause und STOPP
- tasks.py: die Aufgabenliste, die Nova live abhakt
- permissions.py: die Freigabe-Modi Fragen, Bearbeiten erlaubt und Auto
- tools/: welche Werkzeuge es gibt, was sie dürfen und was ihre Schritt-Karte zeigt
- edits.py: Diff, Sicherung und Rückgängig für jede Dateiänderung
- memory.py, history.py: Gedächtnis und Chat-Verlauf
- providers.py: spricht mit Gemini und den anderen Anbietern aus core/ai_providers.py
- session.py: verbindet alles mit PopWin (Qt-Signale für die Oberfläche in ui/nova/)
- voice/: Taste halten, Vorlesen, Hörproben, Weckwort und Live-Gespräch
- pointer.py: Hinzeigen mit der leuchtenden Mini-Kugel
"""
