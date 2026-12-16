"""Sucht die Testklasse, nach der ein späterer Test hart abstürzt (Absturz von Qt oder Windows, nicht ein roter Test).

Stürzt die ganze Testreihe immer an derselben Stelle ab, einzeln aber nie, hat ein Test davor etwas hinterlassen
(einen Hook, ein Fenster, einen Timer), das erst später knallt. Dieses Werkzeug lässt den abstürzenden Test mit immer
kleineren Gruppen der Klassen davor laufen, jede in einem eigenen Prozess, und halbiert so lange, bis die kleinste
Gruppe übrig ist, mit der es noch abstürzt.

    python tests/find_crash.py                      # Ziel: der Vorschaubild-Test im Explorer
    python tests/find_crash.py ExplorerList.test_big_pictures_get_a_small_preview --tries 4
    python tests/find_crash.py --within ClockPlace   # Klasse schon bekannt: nur ihre Tests eingrenzen

Bleibt eine Klasse übrig, grenzt es danach auf einzelne Tests darin ein. Unter Windows hängt es den letzten Eintrag
„Application Error“ aus dem Ereignisprotokoll an: welches Modul (DLL) abgestürzt ist und wo.

Der Bericht steht am Ende in der Konsole und in %TEMP%/popwin-find-crash.txt."""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_TARGET = "ExplorerList.test_big_pictures_get_a_small_preview"
CRASH_FILE = Path(tempfile.gettempdir()) / "popwin-test-crash.txt"  # schreibt tests/test_logic.py per faulthandler
REPORT = Path(tempfile.gettempdir()) / "popwin-find-crash.txt"


def crashed(returncode: int, output: str) -> bool:
    """0 und 1 sind normale Enden (grün oder rot). Alles andere, oder ein Bericht von faulthandler, ist ein Absturz."""
    return returncode not in (0, 1) or "Fatal Python error" in output or "Windows fatal exception" in output


def class_order(script: Path) -> list[str]:
    """Die Testklassen in der Reihenfolge, in der die ganze Reihe sie laufen lässt."""
    result = subprocess.run([sys.executable, str(script), "--list-classes"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=600)
    return [line.strip() for line in result.stdout.splitlines() if line.strip() and not line.startswith("#")]


def test_order(script: Path, name: str) -> list[str]:
    result = subprocess.run([sys.executable, str(script), "--list-tests", name], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=600)
    return [line.strip() for line in result.stdout.splitlines() if line.strip().startswith(name + ".")]


def windows_crash_entry() -> str:
    """Der neueste „Application Error“ aus dem Ereignisprotokoll: abgestürztes Modul, Ausnahme-Code und Stelle."""
    if sys.platform != "win32":
        return ""
    query = "*[System[Provider[@Name='Application Error']]]"
    try:
        result = subprocess.run(["wevtutil", "qe", "Application", f"/q:{query}", "/c:1", "/rd:true", "/f:text"],
                                capture_output=True, text=True, errors="replace", timeout=30)
        return result.stdout.strip()
    except Exception as exc:  # Protokoll nicht lesbar: der Bericht geht trotzdem raus
        return f"(Ereignisprotokoll nicht lesbar: {exc})"


def run(script: Path, names: list[str], timeout: int) -> tuple[bool, str]:
    started = time.monotonic()
    try:
        result = subprocess.run([sys.executable, str(script), *names], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "Zeit abgelaufen"
    output = result.stdout + result.stderr
    if CRASH_FILE.exists():
        output += "\n" + CRASH_FILE.read_text(encoding="utf-8", errors="replace")
    hit = crashed(result.returncode, output)
    print(f"  {len(names) - 1:3d} davor -> {'ABSTURZ' if hit else 'ok'} "
          f"(Code {result.returncode}, {time.monotonic() - started:.0f} s)", flush=True)
    return hit, output


def crashes(script: Path, before: list[str], target: str, tries: int, timeout: int) -> tuple[bool, str]:
    """Ein Absturz in einem der Versuche reicht: Er kommt nicht jedes Mal."""
    for _ in range(tries):
        hit, output = run(script, before + [target], timeout)
        if hit:
            return True, output
    return False, ""


def bisect(script: Path, before: list[str], target: str, tries: int, timeout: int, log) -> tuple[list[str], str]:
    hit, output = crashes(script, before, target, tries, timeout)
    if not hit:
        log("Mit allen Klassen davor kein Absturz in %d Versuchen. Mehr Versuche: --tries 6" % tries)
        return [], ""
    while len(before) > 1:
        half = len(before) // 2
        first, second = before[:half], before[half:]
        log(f"Prüfe {len(first)} + {len(second)} …")
        hit, found = crashes(script, first, target, tries, timeout)
        if hit:
            before, output = first, found
            continue
        hit, found = crashes(script, second, target, tries, timeout)
        if hit:
            before, output = second, found
            continue
        log("Nur beide Hälften zusammen lösen den Absturz aus; weiter halbieren geht nicht.")
        break
    return before, output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", nargs="?", default=DEFAULT_TARGET, help="Klasse.test des abstürzenden Tests")
    parser.add_argument("--tries", type=int, default=3, help="Versuche je Gruppe (Standard 3)")
    parser.add_argument("--timeout", type=int, default=1200, help="Sekunden je Lauf (Standard 1200)")
    parser.add_argument("--within", default="", help="Klasse ist bekannt: nur ihre Tests eingrenzen")
    parser.add_argument("--script", default=str(HERE / "test_logic.py"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    script = Path(args.script)
    lines: list[str] = []

    def log(text: str) -> None:
        print(text, flush=True)
        lines.append(text)

    output = ""
    if args.within:
        culprits = [args.within]
        log(f"Ziel: {args.target}, Verursacher-Klasse vorgegeben: {args.within}.")
    else:
        order = class_order(script)
        target_class = args.target.split(".")[0]
        if target_class not in order:
            log(f"Testklasse {target_class} nicht gefunden.")
            return 2
        before = order[:order.index(target_class)]
        log(f"Ziel: {args.target}, {len(before)} Klassen laufen davor, {args.tries} Versuche je Gruppe.")
        culprits, output = bisect(script, before, args.target, args.tries, args.timeout, log)
    if len(culprits) == 1:  # eine Klasse: weiter bis zum einzelnen Test
        tests = test_order(script, culprits[0])
        if tests:
            log(f"Grenze in {culprits[0]} auf einzelne Tests ein ({len(tests)} Tests) …")
            narrowed, found = bisect(script, tests, args.target, args.tries, args.timeout, log)
            if narrowed:
                culprits, output = narrowed, found
    if culprits:
        log("")
        log("Verursacher (zusammen mit dem Ziel stürzt es ab):")
        for name in culprits:
            log(f"  {name}")
        log("")
        log("Letzter Absturzbericht:")
        log(output[-6000:])
        entry = windows_crash_entry()
        if entry:
            log("")
            log("Windows-Ereignisprotokoll (neuester Application Error):")
            log(entry[-3000:])
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nBericht: {REPORT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
