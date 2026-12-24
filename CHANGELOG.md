# Änderungen

## 4.7.1

- Spiele-Bibliothek für Steam, Epic und GOG mit Covern und Suche.
- Mehr KI-Anbieter wie OpenAI, Claude und DeepSeek für Nova und Suche.
- Topbar-Module frei verschiebbar mit CPU, RAM, Wetter und Text.
- Flüssige Taskbar mit weichen Animationen und gleitenden Vorschauen.
- FPS-Overlay für Spiele mit PresentMon messbar.
- Nova lebendiger mit Animationen, Stimmwelle und fließendem Text.
- Musik-Verlauf mit Statistiken in Player-Karte und Widget.
- Rust-Core (Beta) für Hooks, Fensterliste und Vollbild-Erkennung.
- Fenster per Rechtsklick oder Kürzel immer im Vordergrund halten.
- Einstellungen und PopWin starten deutlich schneller ohne Hänger.

## 4.8.0

- **Die neue Nova:** Nova arbeitet jetzt wie ein Agent im gewohnten Seitenpanel, im Look von CopilotPlus schlank mit kleinem Orb, Chat-Blasen und einer einklappbaren Seitenleiste für Chat, Verlauf, Gedächtnis, Werkzeuge und Personas. Modell, Freigabe-Modus und Kosten findest du in den Einstellungen. Sie plant Aufgaben mit einer Liste, die sie live abhakt, zeigt jeden Schritt als Karte und fragt je nach Modus („Fragen“, „Bearbeiten erlaubt“ oder „Auto“) nach Freigabe. Jede Dateiänderung siehst du als Diff zum Annehmen oder Ablehnen, und „Rückgängig“ holt die alte Fassung zurück. STOPP bricht sofort ab, und bewegst du die Maus, während Nova sie steuert, pausiert sie.
- **Nova spricht und zeigt:** Halte F9 und sprich, sag „Nova“ oder dein eigenes Weckwort (offline erkannt) oder starte mit dem Wellen-Knopf ein Live-Gespräch, das auf Wunsch nach Novas Antwort endet. Ein Klick auf 🎤 schaltet das Mikro dabei aus und wieder an, ein kurzer Ton markiert Anfang und Ende, und jede Nachricht bekommt ihre eigene Blase. Zum Vorlesen stehen alle Stimmen aller Anbieter mit Hörproben bereit, und fragst du, wo etwas ist, fliegt eine leuchtende Kugel in der Farbe deiner Persona dorthin.
- **Einrichtung mit KI-Anbieter:** Wer Nova aktiviert, wählt gleich den KI-Anbieter und trägt seinen API-Key ein, oder überspringt beides für später.
- **API-Keys aufgeräumt:** In „KI & Modelle“ siehst du nur noch die Keys der Anbieter, die du gewählt hast. Alles Weitere, etwa der Gemini-Key für die Stimme, liegt eingeklappt darunter.
- **Live-Bild vom Ausschnitt:** Zieh einen Rahmen um den Chat oder die Wartezeit, und nur dieser Teil läuft als Live-Bild weiter. Ein zweiter Klick zeigt wieder das ganze Fenster.
- **Sag Bescheid, wenn’s fertig ist:** Per Rechtsklick auf den Task meldet sich PopWin, sobald ein Download oder Render durch ist, und fährt auf Wunsch danach den PC herunter. Bricht der Fortschritt vorher ab, bleibt der PC an (Windows 11).
- **Ablage in der Taskbar:** Zieh Dateien, Bilder oder Text auf einen Knopf, sammle sie dort und leg sie zusammen woanders ab. Deine Originale bleiben, wo sie sind.
- **Zwischenablage mit Bildern:** Der Verlauf merkt sich jetzt auch Bilder und hat ein eigenes Fenster. Was ein Passwort-Manager als geheim markiert, lässt er weg.
- **Nova-Rezepte:** Hat Nova etwas gut gelöst, merkst du es als Rezept und startest es später mit einem Klick, über die Suche oder mit einem eigenen Tastenkürzel.
- **Look an Freunde schicken:** Design, Leisten und Widgets als eine Datei mit Vorschaubild. Notizen, Apps, Pfade und Schlüssel sind nicht dabei, und nach dem Öffnen lässt sich alles zurücknehmen.
- **Neues Theme „Liquid“:** Das Liquid Glass aus Hydra AI für ganz PopWin. Leisten, Fenster, Widgets und Knöpfe sind gewölbtes Glas, das an den Rändern bricht, was wirklich dahinter liegt, auch live bei animierten Hintergründen wie Wallpaper Engine, und Knöpfe federn beim Drücken wie Gelee.
- **Winter und Silvester:** Leiser Schnee auf dem Desktop bis Ende Februar und Feuerwerk an Silvester um Mitternacht. Beides ruht im Vollbild.
- **Beim Streamen unsichtbar:** Auf Wunsch fehlen Nova, Benachrichtigungen und Live-Bilder von PopWin in Discord, OBS und Aufnahmen, du selbst siehst sie weiter.
- **Selbstschutz:** Macht eine Funktion immer wieder Ärger, pausiert PopWin nur diese, sagt dir Bescheid und lässt den Rest weiterlaufen.
- **Problem melden:** Ein Knopf stellt ein bereinigtes Log zusammen, auf Wunsch mit KI-Zusammenfassung. Verschickt wird erst etwas, wenn du es selbst abschickst.
- **Sicherer Paket-Import:** PopWin sortiert mehrere Pakete jetzt richtig, warnt vor älteren Paketen und prüft vor dem Schreiben, ob danach noch alle Teile zusammenpassen. Ältere Dateien markiert es einzeln, und startet PopWin nach einem Import nicht, nimmt es ihn von selbst zurück.
- **Kein Absturz mehr beim Zeichnen:** Die Hängerwache konnte PopWin mitten im Zeichnen eines Fensters zum Absturz bringen. Sie schaut jetzt nur noch zu, ohne etwas festzuhalten.
- **Spiele-Bibliothek:** Alle Spiele von Steam, Epic und GOG in einem eigenen Fenster mit Covern, Suche und „zuletzt gespielt“. Start über das Home-Menü oder die Suche, eigene Spiele lassen sich hinzufügen.
- **FPS-Overlay:** Zeigt FPS, 1 % Low, Frametime, CPU, GPU und RAM in einer Ecke, solange ein Spiel läuft. Gemessen wird mit Intels PresentMon, das PopWin auf Wunsch lädt und einmal freigibt.
- **Musik-Verlauf:** PopWin merkt sich, welche Songs du gehört hast, mit Statistik für heute, die Woche und den Monat in der Player-Karte und als Widget.
- **Topbar-Module:** Verschiebe Symbole frei zwischen links, Mitte und rechts. Neu dazu: CPU, RAM, Wetter mit Vorhersage und ein eigener Text.
- **Immer im Vordergrund:** Halte ein Fenster per Rechtsklick auf den Task oder per Tastenkürzel über allen anderen.
- **Mehr Zahlen an den Icons:** Ungelesene Nachrichten aus dem Fenstertitel wie „(3) Discord“ erscheinen als rote Zahl, und unter Windows 11 zeigt der Task den Fortschritt von Downloads und Kopiervorgängen.
- **Neue Funktionen selbst wählen:** Nach einem Update fragt PopWin bei großen neuen Funktionen, ob du sie nutzen möchtest.
- **Flüssigere Taskbar:** Fährst du über die Apps, gleitet die Fenster-Vorschau weich von App zu App und blendet das neue Bild ein, statt zu springen. Vergrößerte Icons wachsen und schrumpfen sanft wie am Mac. Schließt du eine App, schrumpft ihr Icon weich weg und die anderen rücken nach.
- **Flüssiger überall:** Die Einstellungen öffnen sich fast sofort, der Wechsel zwischen Hell und Dunkel hält PopWin kürzer an, und Icons in Suche und Benachrichtigungen laden im Hintergrund.
- **Weniger Hänger:** Die Taskbar wartet nicht mehr auf Windows, wenn eine App ein neues Icon braucht, die Oberfläche kommt schneller wieder dran, und die Hängerwache schreibt zu jedem Hänger, wer schuld war.
- **Ruhiger im Spiel:** Solange ein Vollbild-Spiel läuft, fragt PopWin Windows seltener ab und pausiert, was du gerade nicht siehst.

## 4.7.0

- **Live-Bild:** Lass eine App als kleines, frei skalierbares Video oder Fenster weiterlaufen – sogar über Vollbild-Spielen und wenn die App minimiert ist, damit du nichts verpasst.
- **Live-Bild sauber platzieren:** Beim Verschieben hilft dir ein Zielgitter, das Bild passgenau an Ecken oder Rändern einrasten zu lassen, damit es immer ordentlich sitzt und sich per Tastenkürzel oder über Bildschirme hinweg blitzschnell bewegen lässt.
- **Live-Bild noch angenehmer:** Genieße flüssige Animationen beim Berühren mit der Maus, wähle eigene Eckenformen, verändere die Größe mit visueller Hilfe und erkenne sofort, wenn die Haupt-App aktiv ist.
- **Ordner in der Taskbar:** Sortiere deine Apps in übersichtliche Ordner als farbige Chips oder Symbole, damit deine Taskbar aufgeräumt bleibt, Apps im Hintergrund weiterarbeiten und Nachrichten gebündelt ankommen.
- **KI-Persönlichkeiten:** Erstelle eigene KI-Assistenten mit eigenem Namen, Stimme und Aussehen, wechsle sie mit einem Klick aus und lass Chats automatisch benennen.
- **KeyStack ist eingebaut:** Starte Programme, Musik oder Webseiten ganz bequem mit hintereinandergeschalteten Tastenkürzeln und behalte über die Einstellungen die volle Kontrolle.
- **Hinweis bei Überlastung:** Erhalte bei zu viel Auslastung eine kurze Warnung mit direktem Blick auf die größten Strom- und Speicherfresser, um diese sofort zu bremsen oder zu beenden.
- **Größe der Oberfläche:** Passe die Ansicht aller PopWin-Fenster und Leisten stufenlos von 75 bis 200 % an deine Bedürfnisse an.
- **Vollbild-Spiele:** Wechsle problemlos mit Alt+Tab aus Spielen heraus, ohne dass sich andere Apps störend in den Vordergrund drängen.
- **Screenshots mit Win+Umschalt+S:** Nimm deinen Bildschirm auf, ohne dass PopWin-Leisten wegrutschen oder Fenster unkontrolliert springen.
- **Fenster-Regeln:** Kleine Zusatzfenster und Einstellungen öffnen sich wieder in ihrer gewohnten, fehlerfreien Größe.
- **Aufgeräumte Einstellungen:** Finde alle Optionen für Designs und Leisten nun übersichtlich und ohne doppelte Einträge oder Anzeigefehler.
- Profitiere von einem stabilen Import-Fenster, das auf jeden Bildschirm passt und immer bedienbar bleibt.
- Genieße eine deutlich höhere Stabilität, da das Programm nun noch zuverlässiger arbeitet und Programmierfehler bei der Speicherverwaltung behoben wurden.
- Verhindere Abstürze beim Laden großer Vorschaubilder, wenn sich Fenster plötzlich schließen.
- Klicke nach dem Leeren des Papierkorbs sofort wieder ungestört auf deine Taskbar.
- Erlebe, dass Live-Bilder nach dem Minimieren zuverlässig weiterlaufen und nicht schwarz bleiben.
- Verabschiede dich von Leistungsbremsen beim Beenden, da PopWin genutzte Windows-Dienste nun sauber und fehlerfrei freigibt.
- Erlebe ein sauberes Schließen aller Elemente, inklusive der Uhr über der Taskbar-Mitte.

## 4.6.0

- Ein neuer Musik-Player im modernen Stil sitzt in der Taskleiste: Er zeigt Bild und Titel, wächst per Klick butterweich zu einer großen Karte aus, lässt dich direkt im bunten Zeitstrahl spulen und passt die schmale Taskleiste automatisch an.
- Mehrere Musik- oder Video-Apps gleichzeitig nutzen: Wechsle in einer animierten Ansicht zwischen verschiedenen Medien-Apps, steuere die zuletzt genutzte App über die Pille und schalte Zufall, Wiederholung oder das Audiogerät direkt um.
- Live-Songtexte zum Mitsingen: Der genaue Text läuft zeitgenau mit, hebt die aktuelle Zeile hervor und lässt dich per Klick direkt im Song an diese Stelle springen.
- Ein völlig neuer Medien-Player für Widgets und Taskleiste: Genieße ein bildfüllendes Cover mit dunklem Verlauf und übersichtlich zentrierten Bedienelementen, das im laufenden Betrieb als schicke Karte ohne Rahmen schwebt.
- Noch zuverlässigerer Medien-Player: Spotify, Crunchyroll und andere Apps werden jetzt fehlerfrei mit echtem Song-Fortschritt, passenden Seriennamen und fehlenden Infos angezeigt.
- Kalender direkt an der Uhr: Ein Klick auf die Uhr öffnet eine übersichtliche Monatsansicht mit Kalenderwoche, Feiertagen und deinen Windows-Terminen, durch die du bequem scrollst und mit wenigen Klicks neue Termine anlegst.
- Komplett überarbeitete Einstellungen im Windows-11-Stil: Übersichtlich aufgeteilt in neun Kategorien mit Kacheln, klickbarem Pfad oben, zusammengelegten Doppel-Einträgen, zentralen Tastenkürzeln und einer blitzschnellen Suche.
- Tastenkürzel völlig frei belegen: Bestimme eigene Tasten für Fenster-Anordnung, Audio, virtuelle Desktops, App-Starts und eigene Textbausteine.
- Vielseitige Profile für jede Situation: Schalte mit „Arbeit“ oder „Gaming“ Designs, Hintergründe und Leisten vollautomatisch per Klick, App-Start, Uhrzeit oder Monitor um.
- Präzisere Fenster-Regeln: Lass Apps auf Wunsch immer am selben Platz öffnen, verhindere das Verrutschen bei Größenänderungen und schütze Fenster davor, unter der Leiste zu verschwinden.
- Helligkeit für jeden Bildschirm separat regeln: Passe die Leuchtkraft auch bei externen Monitoren direkt in den Schnelleinstellungen individuell an.
- Besserer Nova-Chatverlauf: Führe alte Chats in neuen Tabs weiter, benenne sie um, pette sie fest, lösche sie oder lass lange Unterhaltungen im Hintergrund für den perfekten Überblick zusammenfassen.
- Automatisch aufgeräumte Benachrichtigungen: Sobald du eine App öffnest, verschwinden deren Meldungen von selbst aus Taskbar, Glocke und Panel.
- Keine verpassten Admin-Abfragen: Wartet eine Sicherheitsabfrage auf dich, blinkt das Schild-Symbol in der Taskleiste orange auf und öffnet sich direkt beim Klick.
- Widgets bleiben zuverlässig im Hintergrund: Ein Klick auf den freien Desktop drückt deine Widgets nicht mehr über andere Programme.
- Einfaches Importieren von Paketen: Spiele Einstellungen und Updates ganz einfach per Doppelklick, über die Suche oder durch das Einlesen mehrerer Dateien im richtigen Format ein und mache Änderungen bei Bedarf rückgängig.
- Reibungslose Updates: PopWin installiert Aktualisierungen ab sofort vollautomatisch und ohne lästige Sicherheitsabfragen, die an gesperrten Dateien scheitern könnten.
- Neue Diagnose-Seite: Behalte Fehlermeldungen, Systemlast und Hänger im Blick und exportiere ein sauberes Fehlerprotokoll mit nur einem Klick.
- Änderungen in den Einstellungen einfach rückgängig machen: Nutze dafür gewohnt bequem die Tastenkombination Strg + Z.
- Der Explorer findet doppelte Dateien und benennt Massen von Dateien in einem Rutsch um – inklusive praktischer Rückgängig-Funktion.
- Noch flüssigeres Arbeiten: Getippte Buchstaben tauchen sofort in der Suche auf, Songtexte verbrauchen spürbar weniger Leistung, Hintergründe beenden sich sauber und nervige Farbprofil-Warnungen gehören der Vergangenheit an.

## 4.5.2

- Setup beendet nun laufende PopWin-Instanzen automatisch.
- Bei Blockaden werden alte Dateien zur Seite geschoben.
- Andernfalls folgt ein klarer Hinweis auf das blockierende PopWin.
- Bietet Option zur Installation als Administrator an.

## 4.5.1

- **Setup repariert:** Die Installation brach ab, wenn noch ein PopWin lief, das sich nicht beenden ließ (zum Beispiel mit Administratorrechten), und zeigte nur „pid 280“. Jetzt beendet das Setup laufende PopWins zuverlässig. Klappt das nicht, sagt es klar, was zu tun ist, und bietet „Als Administrator installieren“ an.

## 4.5.0

- **Neues Design „Aurora“** ist jetzt Standard, das bisherige Design bleibt als „Klassisch (Liquid Glass)“ wählbar.
- **Sprache folgt Windows:** PopWin übernimmt die Windows-Anzeigesprache automatisch und lässt sich unter Einstellungen → Design → Sprache und Region umstellen. Neu dazu kommen Deutsch, Italienisch, Niederländisch, Polnisch, Portugiesisch (Brasilien), Türkisch, Japanisch und Chinesisch (vereinfacht).
- **Einstellungen** öffnen sich in einem normalen Windows-Fenster, die Seiten sind in Kategorien sortiert, neu ist der Modus „Reduzierte Bewegung“.
- **Suche kann mehr:** Rechner, Umrechnen, Timer, Dateisuche, Web-Suche und ein Zwischenablage-Verlauf, alles in der eingestellten Sprache.
- **Taskbar:** Ein Icon beim Ziehen kurz festhalten wechselt zur App. Mittelklick, Mausrad, Fenster anordnen und Stummschalten direkt auf den Icons.
- **Neue Hintergründe** Polarlicht, Raster und Glut. Der Hintergrund kann nach Uhrzeit wechseln, braucht weniger RAM und pausiert hinter verdeckten Fenstern und im Akkubetrieb.
- **Explorer:** Tabs lassen sich beim Ziehen wechseln. Hell und Dunkel können der Uhrzeit folgen, Einstellungen werden automatisch gesichert.
- **Neuer Player-Look wie bei Windows:** Das Cover füllt die ganze Karte als weicher Hintergrund, Titel, Fortschrittsleiste und Knöpfe stehen mittig darauf. Im Medien-Widget steht links zusätzlich das scharfe Cover, dazu Künstler und größere Knöpfe. Die Fortschrittsleiste zeigt, wie weit der Song schon ist.
- **Neue Erweiterung „TexttoSpeech for Windows“:** ein kompaktes Textfeld, das Text per Roboter-Stimme gleichzeitig auf den Kopfhörern und einem virtuellen Mikrofon für Voice-Chats ausgibt. Ohne Last im Leerlauf, mit eigenen Einstellungen für Stimme, Tempo, Design, Geräte und Tastenkürzel.
- **Fehlerbehebungen:** Taskleiste auf schwachen PCs, weniger Leerlauf-Last der Leisten, das Notizen-Widget lässt sich sauber skalieren, der ^-Pfeil öffnet die versteckten Symbole wieder zuverlässig.
- **Speichern:** Änderungen werden gesammelt und mit Wiederholung gesichert, eine gesperrte settings.json wird nie mit Standardwerten überschrieben.
- **Setup und Start:** gehärteter Installer und Deinstaller. PopWin startet jetzt direkt beim Anmelden statt erst nach einer Weile, und die Windows-Taskleisten auf den anderen Bildschirmen blitzen dabei nicht mehr kurz auf.
- **Vollbild bleibt oben:** Läuft schon ein Spiel oder eine App im Vollbild, wenn du PopWin startest, neu startest oder die Topbar wieder einschaltest, schiebt die Topbar es nicht mehr nach unten. Sie nimmt sich ihren Platz erst, wenn das Vollbild zu ist.
- **Taskbar live:** Schließt du ein Programm, verschwindet es sofort aus der Taskbar, neue Fenster erscheinen genauso schnell.

## 4.0.1

- Spiele wie Geometry Dash werden jetzt auch mit eingeblendeten Overlay-Programmen zuverlässig als Vollbild erkannt, sodass sie nicht mehr versehentlich verkleinert werden.
- Taskleiste und obere Leiste drängen sich beim Öffnen von Nova nicht mehr ins Bild und verschieben das Spiel nicht mehr nach unten.
- Bereits durch die Leisten verschobene Spiele erhalten ihren Platz auf dem Bildschirm automatisch zurück.

## 4.0.0

- Mit der Windows-Taste holen Sie Taskbar, Topbar und Home-Menü jetzt superschnell, flüssig und ohne lästiges Aufblitzen in den Vollbildmodus.
- Ein Klick zurück ins Spiel gibt die Leisten sofort frei, sodass Sie ohne Wartezeit weiterspielen können.
- In Spielen wie Fortnite haben Sie keine hängende oder ruckelnde Maus mehr, da PopWin während des Vollbilds keine Mausbewegungen verarbeitet.
- PopWin verkleinert laufende Vollbild-Spiele oder -Videos (wie Valorant) nicht mehr versehentlich, sodass der volle Bildschirm genutzt wird.
- Eine neue Sprachanzeige (z. B. „DEU“) zeigt die Tastatursprache, ein Klick schaltet weiter, und zwei neue Knöpfe für Bildschirm-Projektion und Screenshots sorgen für mehr Komfort.
- Ein Klick auf Ihren Benutzernamen öffnet ein praktisches Profil-Menü zum Sperren, Benutzer wechseln oder Abmelden, während die offenen Fenster erreichbar bleiben.
- Rote Zahlen auf App-Icons zeigen Ihnen neue Nachrichten von Discord oder Mail auf einen Blick, die nach dem Lesen automatisch verschwinden.
- Ein neues, schwebendes Dock lässt sich als runde Pille mit frei einstellbarem Abstand zum Bildschirmrand nutzen.
- Bei runden UI-Stilen gehören hässliche, dunkle Ecken der Vergangenheit an, da alle Menüs und Widgets jetzt sauber dargestellt werden.
- Die Einstellungen für Monitore wurden vereinfacht, sodass Sie alles zu Topbar und Taskbar direkt auf den jeweiligen Seiten finden.
- Die neue Seite „Teilen & Presets“ erlaubt es Ihnen, Ihre Einstellungen zu sichern, zu laden oder einfach als Datei mit Freunden zu teilen, ohne private Daten preiszugeben.
- Das Home-Menü öffnet sich spürbar schneller, und im Hintergrund pausieren die Leisten bei laufenden Spielen oder Videos, um wertvolle Rechenleistung zu sparen.
- Taskbar-Icons können auf Wunsch beim Darüberfahren wie auf dem Mac sanft größer werden.
- Dank einer übersichtlicheren Auswahl an ruhigen und modernen Design-Stilen finden Sie sofort den Look, der Ihnen am besten gefällt.
- Ein schicker, animierter Neon-Setup-Bildschirm führt Sie beim ersten Start entspannt durch alle wichtigen Grundeinstellungen.
- Nach jedem Update werden Ihnen die wichtigsten Neuerungen kurz und übersichtlich vorgestellt, damit Sie immer auf dem Laufenden sind.
- Auf der neuen Theme-Seite basteln Sie sich mit Live-Vorschau ganz einfach eigene Designs aus Farben, Transparenzen und Leuchteffekten zusammen.
- Neue Apps ploppen sanft in die Taskbar, und Sie können Symbole wie Home, Suche oder Player ganz leicht per Drag-and-drop verschieben.
- Die Vergrößerung der Taskbar-Icons reagiert jetzt noch flüssiger und setzt ein, sobald sich die Maus von oben nähert.
- Der neue Leisten-Designer macht das An- und Ausschalten sowie das Sortieren von Symbolen per Klick und Ziehen kinderleicht.
- Sie können aus fünf verschiedenen Startmenü-Varianten wählen und diese dank Live-Vorschau direkt ausprobieren.
- Über die neue Leistungsseite wählen Sie zwischen Sparsam, Ausgewogen und Schön, um Akku zu sparen oder Windows im Hintergrund zu entlasten.
- Das kurze Aufblitzen von kleinen Fenstern beim Start und in den Schnelleinstellungen wurde komplett behoben.
- Neu strukturierte Einstellungskategorien und verständlichere Namen sorgen dafür, dass Sie sich sofort zurechtfinden.
- Das Dev-Menü hilft Ihnen bei Fehlern mit klaren Rotstift-Hinweisen und bietet praktische KI-Hilfe zum Zusammenfassen von Texten.
- Der Claude-Knopf in der Taskbar hat jetzt genau die perfekte Größe wie der Home-Knopf.
- In den Schnelleinstellungen und im Lautstärke-Fenster wechseln Sie nun mit einem Klick zwischen Ton-Ausgabe und -Eingabe, um Ihr Mikrofon direkt einzustellen.
- Ein neues Mikrofon-Fenster in der Topbar zeigt Ihnen den Pegel, regelt die Stummschaltung und verrät, welche App gerade Ihr Mikrofon nutzt.
- Symbole rechts in der Topbar lassen sich nun wie in der Taskbar weich und fließend mit der Maus verschieben.
- Ein Rechtsklick auf Topbar-Symbole wie Netzwerk oder Lautstärke öffnet sofort das dazugehörige Menü.
- Benachrichtigungen bieten Ihnen jetzt einen praktischen „Nicht stören“-Knopf direkt unten an.
- Auf der Übersichtsseite in den Einstellungen sehen Sie Ihr aktuelles Theme in einer Vorschau und wechseln es direkt über ein Dropdown-Menü.
- Das Claude-Zeichen in der Taskbar ist für eine bessere Bedienbarkeit etwas größer geworden.

## 3.8.5

- Explorer: KI-gestützte Dateisortierung mit interaktiver Vorschau, Ordner-Verschiebung (mit Strg+Z Rückgängig) und virtueller Themen-Gruppierung
- Nova: Anpassbare KI-Persönlichkeit (System-Prompt) in den Einstellungen mit Zurücksetzen-Funktion
- Nova: Zuverlässiges Weiterreden bei langen Persönlichkeiten und Folgefragen durch Gemini-3.8-Live-Upgrade und automatischen Sprach-Fallback
- Explorer KI-Sortieren: Ordnernamen der KI werden bereinigt (keine Pfade wie „..\“, keine verbotenen Zeichen), jede Datei nur einmal, gesperrte Dateien brechen die Sortierung nicht mehr ab, Rückgängig überschreibt nie neue Dateien, Ansicht-Gruppen gelten nur für ihren Ordner.
- Nova-Stimme: Antwortet „gemini-3.8-live“ nicht, verbindet Nova automatisch mit dem bewährten „gemini-3.1-flash-live-preview“.
- 8 neue UI-Stile, jeder mit eigener Designsprache und Kachel-Effekt: Dunkles Glas (Liquid Glass), Obsidian (Neubrutalismus), Nova Galaxie (Aurora), Frostglas (weiches Milchglas), Neon-Kontur (Cyberpunk), Bernstein (Skeuomorph, Messing), Graphit rund (Neumorphismus), Ozean (fließende Wellenform). Neue Einstellungen „Kacheln um die Icons“ und „Form der Kacheln“ (Komplett rund) unter Design. Frostglas bleibt im Dunkel-Modus auch auf hellen Hintergründen lesbar.
- Kachel-Stile: Taskbar mit runderen Ecken als die 8 px von Windows (Fenster samt Blur wird rund zugeschnitten), nur bei den neuen Stilen.
- Glas-Familie im Stil von Liquid Glass: Klarglas, Rosé-Glas, Smaragd-Glas, Prisma-Glas (Regenbogen-Kante), Rauchglas und Flüssigglas (Apple-ähnliche Lichtkante, gewölbte Kacheln mit hellem Kern). Kachel-Stile überarbeitet: nur Neon-Kontur hat noch eine volle Umrandung.

## 3.8.4

- **Suchleisten-Navigation per TAB:** Mit TAB und Shift+TAB (sowie den Pfeiltasten) kann nach einer Suche direkt durch die angezeigten Treffer navigiert werden.
- **Taskbar als Seitenleiste (links/rechts):** Die Taskleiste kann nun flexibel am linken oder rechten Bildschirmrand als vertikale Seitenleiste platziert werden (inkl. automatischer Layout-Anpassung und Bildschirmplatz-Reservierung).
- **Nova-Artefakte Fehlerbehebung:** Verhindert das optische Glitchen und Überlappen des „Neues Artefakt“-Buttons mit dem Zurück-Button und dem Titel beim Wechsel in die Artefakt-Detailansicht.
- **Notiz-Widget frei vergrößerbar:** Das Notizzettel-Widget lässt sich über den Eckgriff unten rechts stufenlos nach rechts und nach unten vergrößern und verkleinern, wobei sich das Textfeld dynamisch mit anpasst.
- **Messwert- & Netz-Tempo-Widgets frei skalierbar & sauberes Layout:** Behebt das automatische Anwachsen der Widgets beim Ziehen am Eckgriff; Download- und Upload-Raten sind beim Netz-Tempo nun übersichtlich zusammen unten unter dem freien Verlauf platziert.

## 3.8.3

- **Neuer Hintergrund „Null“:** ein riesiger kalter Mond hinter dreidimensionalen Stacheln, ein weicher Schein, Filmkorn und leichte Farbsäume. „Scherben“ bleibt, wie er ist.
- **Taskbar-Stabilität & Neu laden per Rechtsklick:** verhindert hängende Maus-, Drag- und Fokus-Zustände auf der Taskbar, holt minimierte Fenster zuverlässig zurück in den Vordergrund und setzt die Leiste bei Rechtsklick sowie über „Taskbar neu laden“ sofort zurück.
- **Sidebar-Unterstützung (links/rechts):** ermöglicht im Dev-Build das Platzieren der Taskbar als vertikale Seitenleiste am linken oder rechten Bildschirmrand inkl. AppBar-Reservierung, Rand-Erkennung und vertikalem Drag & Drop.
- **Such-Ranking nach Nutzungshäufigkeit & Claude-Knopf umschaltbar:** oft genutzte Apps mit Suchbegriff im Namen (z. B. „Minecraft Launcher“) werden vor weniger genutzten exakten Treffern priorisiert; der Claude-Knopf kann in Taskbar-Kontextmenü und Einstellungen wie die anderen Hauptbuttons ein- und ausgeschaltet werden.

## 3.8.2

- **Updates laufen durch:** Nach „Jetzt aktualisieren“ installiert das Setup sofort, bleibt dabei sichtbar im Vordergrund und startet PopWin danach von selbst neu. Vorher wartete es versteckt hinter den Leisten auf einen Klick.

## 3.8.1

- **Update-Suche sagt, woran es liegt:** Statt immer „Keine Verbindung“ unterscheidet PopWin jetzt zwischen fehlendem Internet, einer Update-Quelle, die es nicht gibt, zu vielen Anfragen und Störungen bei GitHub. Gibt es noch keine neue Version, heißt es „Kein Update gefunden“. Für Updates braucht niemand ein GitHub-Konto.

## 3.8

- **Uhr an genau einem Platz:** Neuer Tab „Uhr“ in den Einstellungen. Ein Klick ins Bild legt fest, wo Uhrzeit und Datum stehen: Topbar rechts oder Mitte, Taskbar links oder rechts oder schwebend über der Taskbar-Mitte.
- **Taskbar-Icons wie bei Windows:** Store-Apps, Java-Spiele wie Minecraft, Python-Programme und Apps ohne eigenes Icon zeigen jetzt dasselbe Symbol wie in der Windows-Taskleiste. Auch Fenster ohne Titel erscheinen jetzt.
- **Einstellungen als echtes Windows-Fenster:** Einrasten mit Win + Pfeiltasten, Animationen beim Öffnen, Minimieren und Maximieren. Nach dem Maximieren springt das Fenster wieder genau an seinen alten Platz.
- **Win-Taste im Vollbild** holt Taskbar und Home-Menü nach vorn.
- **Autostart repariert:** Die Windows-Taskleiste verschwindet beim Anmelden nicht mehr, und PopWin startet ohne die Verzögerung von Windows.
- **Updates:** PopWin sucht beim Start nach einer neuen Version und zeigt, was sich geändert hat.
- Animierte Hintergründe in voller Schärfe, neue Galaxie- und Geometry-Dash-artige Hintergründe; Wallpaper Engine wird nie mehr von selbst beendet.
- Edge-Web-Apps wie Crunchyroll haben ihr eigenes Icon in der Taskbar.
- **Nova-Artefakte:** Nova merkt sich längere Aufgaben selbst: Aufgaben mit Checkliste und Fälligkeit, Notizen, Überwachungen mit Zeitplan und kleine Werkzeuge. Neuer Tab „Artefakte“ im Nova-Panel mit Karten, Fortschritt, Verlauf und Code; Artefakte lassen sich auch selbst anlegen und bearbeiten. Findet eine Überwachung etwas Neues, zeigt PopWin einen Hinweis.
- **Verbindungen:** Nova richtet mit dir Anbindungen an Dienste wie OVH ein. Die Keys trägst du in PopWin ein, sie bleiben im Windows-Anmeldespeicher; Nova sieht sie nie. Werkzeuge laufen in einem eigenen Prozess, und vor jeder neuen Code-Fassung siehst du den Code.
- **Nova spricht wieder live:** Mit Stimme läuft Nova über Gemini Live, wie früher: Das Mikrofon hört, solange du sprichst, stoppt bei einer Pause von selbst und zeigt live, was es verstanden hat. Stimme und Sprechweise sind wieder einstellbar, und du kannst Nova einfach sagen, wie sie klingen soll.
- **Symbolleiste über der Taskbar** ist jetzt eine Beta für alle. Schwebt auch die Uhr über der Taskbar-Mitte, wählst du, wer unten sitzt, auch direkt im Bild des Uhr-Tabs.
- **Topbar:** Das Akku-Symbol zeigt den echten Füllstand, der Lautsprecher je nach Lautstärke weniger oder mehr Wellen.
- **Widgets** bleiben bei Win + D stehen. Das Notiz-Widget lässt sich wieder sauber größer und kleiner ziehen.
- **PopWin-Apps sind jetzt Beta und ab Werk aus:** Explorer, Editor, Terminal und PowerShell Studio ersetzen die Windows-Apps erst, wenn du sie unter Einstellungen → Beta einschaltest.
- **Ruhiger Start:** PopWin öffnet beim Start keine Fenster mehr, auch nicht beim zweiten Start oder nach einem Neustart. Nur beim allerersten Mal erscheinen die Einstellungen auf der Setup-Seite.
- **Notausgang im Startmenü:** Das Setup legt den Eintrag „Windows-Taskleiste wiederherstellen“ an. Er holt die Windows-Taskleiste zurück, falls sie einmal fehlt.
