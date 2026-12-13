# PopWin Rust-Core (Beta)

Die zeitkritischen Teile von PopWin in Rust, als Python-Modul `popwin_native` (PyO3, abi3 ab Python 3.10).
Eingeschaltet wird es unter Einstellungen → Beta → „Rust-Core aktivieren“, es wirkt nach einem Neustart.
Fehlt das Modul oder ist der Schalter aus, läuft alles wie bisher in Python (`core/native.py`).

Was in Rust läuft:
- `InputHooks`: Low-Level-Maus- und Tastatur-Hook in einem eigenen Thread, der Python nie anfasst
  (Desktop-Rechtsklick mit UI-Automation-Prüfung, Win+S, Win-Taste allein). Ereignisse gehen als
  Thread-Nachricht `WM_NATIVE_EVENT` an den Python-Hook-Thread (`core/shell_hooks.py`).
- `task_windows()`: die Fensterliste der Taskbar (gleiche Regeln wie `win_api._is_task_window`).
- `fullscreen_candidates()`: Vollbild-Kandidaten von oben nach unten für den Vollbild-Wächter.

## Bauen

`python build.py` baut das Modul automatisch mit, wenn Rust installiert ist (https://rustup.rs, unter Windows
mit den Visual Studio Build Tools). Von Hand:

```
cargo build --release --manifest-path native/Cargo.toml
copy native\target\release\popwin_native.dll core\popwin_native.pyd
```

Unter Linux für Windows (ohne Visual Studio): `rustup target add x86_64-pc-windows-gnu`, MinGW installieren,
dann `cargo build --release --target x86_64-pc-windows-gnu` und `target/x86_64-pc-windows-gnu/release/popwin_native.dll`
als `core/popwin_native.pyd` ablegen.

Tests der Entscheidungslogik (laufen überall): `cargo test --manifest-path native/Cargo.toml`.

## Vergleichen

PopWin schreibt in `popwin.log` Zeilen wie `Leistung Fensterliste (Rust): 1000 Aufrufe, Schnitt 180.0 µs`.
Einmal mit und einmal ohne Rust-Core laufen lassen und die Zeilen vergleichen.
