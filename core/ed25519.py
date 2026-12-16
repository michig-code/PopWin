"""Ed25519-Signaturen nach RFC 8032, in reinem Python, damit PopWin ohne zusätzliche Bibliothek prüfen kann.

Gebraucht wird es nur für die kleinen Manifeste der Pakete; dafür ist es schnell genug. Signieren kann es auch, damit
das Werkzeug zum Erstellen der Pakete keine weitere Abhängigkeit braucht."""
from __future__ import annotations

import hashlib

_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_I = pow(2, (_P - 1) // 4, _P)  # Quadratwurzel aus -1


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _x_from_y(y: int, sign: int) -> int | None:
    if y >= _P:
        return None
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if xx == 0:
        return None if sign else 0
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P:
        x = x * _I % _P
    if (x * x - xx) % _P:
        return None
    if x & 1 != sign:
        x = _P - x
    return x


# Punkte in erweiterten Koordinaten (X, Y, Z, T) mit x = X/Z, y = Y/Z, x*y = T/Z
def _add(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    aa = (y1 - x1) * (y2 - x2) % _P
    bb = (y1 + x1) * (y2 + x2) % _P
    cc = 2 * t1 * t2 * _D % _P
    dd = 2 * z1 * z2 % _P
    e, f, g, h = bb - aa, dd - cc, dd + cc, bb + aa
    return e * f % _P, g * h % _P, f * g % _P, e * h % _P


def _multiply(scalar: int, point):
    result = (0, 1, 1, 0)
    while scalar:
        if scalar & 1:
            result = _add(result, point)
        point = _add(point, point)
        scalar >>= 1
    return result


_GY = 4 * pow(5, _P - 2, _P) % _P
_GX = _x_from_y(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)


def _encode(point) -> bytes:
    x, y, z, _t = point
    zi = pow(z, _P - 2, _P)
    x, y = x * zi % _P, y * zi % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decode(data: bytes):
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _x_from_y(y, sign)
    if x is None:
        return None
    return x, y, 1, x * y % _P


def _equal(a, b) -> bool:
    x1, y1, z1, _ = a
    x2, y2, z2, _ = b
    return (x1 * z2 - x2 * z1) % _P == 0 and (y1 * z2 - y2 * z1) % _P == 0


def _expand(secret: bytes) -> tuple[int, bytes]:
    digest = _sha512(secret)
    scalar = int.from_bytes(digest[:32], "little")
    scalar &= (1 << 254) - 8
    scalar |= 1 << 254
    return scalar, digest[32:]


def public_key(secret: bytes) -> bytes:
    """Öffentlicher Schlüssel (32 Byte) zum geheimen Startwert (32 Byte)."""
    if len(secret) != 32:
        raise ValueError("Der geheime Schlüssel muss 32 Byte lang sein.")
    scalar, _prefix = _expand(secret)
    return _encode(_multiply(scalar, _G))


def sign(secret: bytes, message: bytes) -> bytes:
    scalar, prefix = _expand(secret)
    public = _encode(_multiply(scalar, _G))
    r = int.from_bytes(_sha512(prefix + message), "little") % _L
    big_r = _encode(_multiply(r, _G))
    h = int.from_bytes(_sha512(big_r + public + message), "little") % _L
    s = (r + h * scalar) % _L
    return big_r + int.to_bytes(s, 32, "little")


def verify(public: bytes, message: bytes, signature: bytes) -> bool:
    """True nur bei einer gültigen Signatur; jede Form von kaputten Daten ergibt False."""
    try:
        if len(public) != 32 or len(signature) != 64:
            return False
        point_a = _decode(public)
        point_r = _decode(signature[:32])
        if point_a is None or point_r is None:
            return False
        s = int.from_bytes(signature[32:], "little")
        if s >= _L:
            return False
        h = int.from_bytes(_sha512(signature[:32] + public + message), "little") % _L
        return _equal(_multiply(s, _G), _add(point_r, _multiply(h, point_a)))
    except Exception:  # Prüfen darf nie abstürzen
        return False
