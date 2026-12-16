"""Signiert ein PopWin-Paket, damit PopWin es ohne Warnung importiert.

    python tools/sign_package.py PAKET.popwinpkg SCHLÜSSEL.json

SCHLÜSSEL.json enthält „key_id“ und „secret_hex“ (32 Byte als Hex). Die Datei gehört nie ins Repo: Wer sie hat, kann
Pakete erstellen, die PopWin als vertrauenswürdig ansieht. Signiert wird das Manifest; es enthält die Prüfsumme jeder
Datei und deckt so das ganze Paket ab."""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import ed25519, package_import  # noqa: E402


def sign_file(package: Path, key_file: Path) -> str:
    key = json.loads(Path(key_file).read_text(encoding="utf-8"))
    secret = bytes.fromhex(key["secret_hex"])
    key_id = key["key_id"]
    expected = package_import.TRUSTED_KEYS.get(key_id)
    if expected and ed25519.public_key(secret).hex() != expected:
        raise SystemExit(f"Der Schlüssel passt nicht zum Prüfschlüssel „{key_id}“ in PopWin.")
    with zipfile.ZipFile(package) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(entries[package_import.MANIFEST].decode("utf-8"))
    signed = package_import.sign_manifest(manifest, key_id, secret)
    entries[package_import.MANIFEST] = json.dumps(signed, ensure_ascii=False, indent=2).encode("utf-8")
    temporary = package.with_suffix(package.suffix + ".tmp")
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    temporary.replace(package)
    return key_id


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    print("Signiert mit", sign_file(Path(sys.argv[1]), Path(sys.argv[2])))
