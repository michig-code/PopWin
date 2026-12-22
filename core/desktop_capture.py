"""Liest den Desktop-Hintergrund laufend aus, auch wenn er sich bewegt (Wallpaper Engine, eigene Videos).

Windows.Graphics.Capture nimmt nur das Desktop-Fenster auf: Leisten, Widgets und Programme darüber sind nie im Bild und
müssen dafür nicht versteckt werden. Genauso lässt sich ein einzelnes Programm aufnehmen, das hinter dem Glas liegt, etwa
ein Spiel. Die Bilder bleiben auf der Grafikkarte, heraus kommt nur der gewünschte Ausschnitt.
Bewegt sich nichts, liefert Windows kein neues Bild und es entsteht keine Arbeit.

COM direkt über ctypes, weil winsdk die Bilder nur als Ganzes herausgibt. Alle Aufrufe gehören in denselben Faden."""
from __future__ import annotations

import ctypes
import logging
import uuid
from ctypes import POINTER, byref, c_int, c_ubyte, c_uint, c_void_p, wintypes

import numpy as np

log = logging.getLogger(__name__)
BGRA8, STAGING, CPU_READ, MAP_READ = 87, 3, 0x20000, 1
HARDWARE, BGRA_SUPPORT, SDK_VERSION = 1, 0x20, 7
BUFFERS = 2  # eins in der Hand, eins füllt Windows inzwischen
RO_MULTITHREADED = 1
RPC_E_CHANGED_MODE = -2147417850

IDS = {
    "DXGIDevice": "54EC77FA-1377-44E6-8C32-88FD5F44C84C", "Direct3DDevice": "A37624AB-8D5F-4650-9D3E-9EAE3D9BC670",
    "ItemInterop": "3628E81B-3CAC-4C60-B7F4-23CE0E0C3356", "Item": "79C3F95B-31F7-4EC2-A464-632EF5D30760",
    "PoolStatics": "589B103F-6BBC-5DF5-A991-02E28B3B66D5", "Session2": "2C39AE40-7D2E-5044-804E-8B6799D4CF9E",
    "Session3": "F2CDD966-22AE-5EA1-9596-3A289344C3BE", "Closable": "30D5A829-7FA4-4026-83BB-D75BAE4EA99E",
    "SurfaceAccess": "A9B3D012-3DF2-4EE3-B8D1-8695F457D3C1", "Texture": "6F15AAF2-D208-4E89-9AB4-489535D34F9C",
}


class _Size(ctypes.Structure):
    _fields_ = [("width", c_int), ("height", c_int)]


class _TextureDesc(ctypes.Structure):
    _fields_ = [(name, c_uint) for name in ("width", "height", "mips", "layers", "format", "samples", "quality", "usage",
                                            "bind", "cpu", "misc")]


class _Mapped(ctypes.Structure):
    _fields_ = [("data", c_void_p), ("row", c_uint), ("depth", c_uint)]


class _Box(ctypes.Structure):
    _fields_ = [(name, c_uint) for name in ("left", "top", "front", "right", "bottom", "back")]


def _iid(name: str):
    return (c_ubyte * 16)(*uuid.UUID(IDS[name]).bytes_le)


class _Com:
    """Ein COM-Zeiger. Methoden werden über ihren Platz in der Tabelle gerufen."""

    def __init__(self, pointer: c_void_p):
        self.pointer = pointer

    def call(self, slot: int, *arguments, types: tuple = (), checked: bool = True) -> int:
        table = ctypes.cast(self.pointer, POINTER(POINTER(c_void_p))).contents
        result = ctypes.WINFUNCTYPE(c_int, c_void_p, *types)(table[slot])(self.pointer, *arguments)
        if checked and result < 0:
            raise OSError(f"COM-Aufruf {slot}: {result & 0xFFFFFFFF:#010x}")
        return result

    def void(self, slot: int, *arguments, types: tuple = ()) -> None:
        table = ctypes.cast(self.pointer, POINTER(POINTER(c_void_p))).contents
        ctypes.WINFUNCTYPE(None, c_void_p, *types)(table[slot])(self.pointer, *arguments)

    def out(self, slot: int, *arguments, types: tuple = ()) -> "_Com | None":
        """Methode, deren letztes Argument einen neuen Zeiger liefert."""
        result = c_void_p()
        self.call(slot, *arguments, byref(result), types=(*types, c_void_p))
        return _Com(result) if result.value else None

    def ask(self, name: str) -> "_Com":
        return self.out(0, _iid(name), types=(c_void_p,))

    def release(self) -> None:
        if self.pointer:
            table = ctypes.cast(self.pointer, POINTER(POINTER(c_void_p))).contents
            ctypes.WINFUNCTYPE(c_uint, c_void_p)(table[2])(self.pointer)
            self.pointer = None


def _factory(class_name: str, interface: str) -> _Com:
    combase = ctypes.WinDLL("combase")
    combase.WindowsCreateString.argtypes = (wintypes.LPCWSTR, c_uint, c_void_p)
    combase.WindowsDeleteString.argtypes = (c_void_p,)
    combase.RoGetActivationFactory.argtypes = (c_void_p, c_void_p, c_void_p)
    text, result = c_void_p(), c_void_p()
    combase.WindowsCreateString(class_name, len(class_name), byref(text))
    try:
        code = combase.RoGetActivationFactory(text, _iid(interface), byref(result))
    finally:
        combase.WindowsDeleteString(text)
    if code < 0:
        raise OSError(f"{class_name}: {code & 0xFFFFFFFF:#010x}")
    return _Com(result)


class Graphics:
    """Der Zugang zur Grafikkarte, einer für alle Aufnahmen. Wirft OSError, wenn Windows keine Aufnahmen kann."""

    def __init__(self):
        self._parts: list[_Com] = []
        combase = ctypes.WinDLL("combase")
        code = combase.RoInitialize(RO_MULTITHREADED)
        if code < 0 and code != RPC_E_CHANGED_MODE:
            raise OSError(f"WinRT: {code & 0xFFFFFFFF:#010x}")
        try:
            self._open()
        except Exception:
            self.close()
            raise

    def _keep(self, part: _Com) -> _Com:
        self._parts.append(part)
        return part

    def _open(self) -> None:
        d3d11 = ctypes.WinDLL("d3d11")
        d3d11.D3D11CreateDevice.argtypes = (c_void_p, c_uint, c_void_p, c_uint, c_void_p, c_uint, c_uint, c_void_p, c_void_p, c_void_p)
        d3d11.CreateDirect3D11DeviceFromDXGIDevice.argtypes = (c_void_p, c_void_p)
        device, context = c_void_p(), c_void_p()
        code = d3d11.D3D11CreateDevice(None, HARDWARE, None, BGRA_SUPPORT, None, 0, SDK_VERSION, byref(device), None, byref(context))
        if code < 0:
            raise OSError(f"Direct3D: {code & 0xFFFFFFFF:#010x}")
        self.device, self.context = self._keep(_Com(device)), self._keep(_Com(context))
        dxgi, wrapped = self._keep(self.device.ask("DXGIDevice")), c_void_p()
        code = d3d11.CreateDirect3D11DeviceFromDXGIDevice(dxgi.pointer, byref(wrapped))
        if code < 0:
            raise OSError(f"Direct3D für WinRT: {code & 0xFFFFFFFF:#010x}")
        self.winrt = self._keep(self._keep(_Com(wrapped)).ask("Direct3DDevice"))
        self.items = self._keep(_factory("Windows.Graphics.Capture.GraphicsCaptureItem", "ItemInterop"))
        self.pools = self._keep(_factory("Windows.Graphics.Capture.Direct3D11CaptureFramePool", "PoolStatics"))

    def close(self) -> None:
        for part in reversed(self._parts):
            part.release()
        self._parts.clear()


class WindowCapture:
    """Nimmt ein Fenster laufend auf. `origin`: seine linke obere Ecke auf dem Bildschirm, in echten Pixeln.
    Wirft OSError, wenn Windows dieses Fenster nicht hergibt."""

    def __init__(self, graphics: Graphics, hwnd: int, origin: tuple[int, int]):
        self.graphics, self.hwnd, self.origin = graphics, hwnd, origin
        self._parts: list[_Com] = []
        self._frame: tuple[_Com, _Com] | None = None  # Aufnahme und ihre Textur
        self._staging: dict[str, tuple[_Com, int, int]] = {}
        self.pool = self.session = None
        try:
            self._open()
        except Exception:
            self.close()
            raise

    def _keep(self, part: _Com) -> _Com:
        self._parts.append(part)
        return part

    def _open(self) -> None:
        self.item = self._keep(self.graphics.items.out(3, self.hwnd, _iid("Item"), types=(wintypes.HWND, c_void_p)))
        self.size = _Size()
        self.item.call(7, byref(self.size), types=(c_void_p,))
        self.pool = self._keep(self.graphics.pools.out(6, self.graphics.winrt.pointer, BGRA8, BUFFERS, self.size,
                                                       types=(c_void_p, c_int, c_int, _Size)))
        self.session = self._keep(self.pool.out(10, self.item.pointer, types=(c_void_p,)))
        for name in ("Session2", "Session3"):  # ohne Mauszeiger, ohne gelben Rahmen; kennt nicht jedes Windows
            try:
                option = self.session.ask(name)
                option.call(7, 0, types=(c_ubyte,), checked=False)
                option.release()
            except OSError:
                pass
        self.session.call(6)

    def advance(self) -> bool:
        """Nimmt das neueste Bild in die Hand. False: seit dem letzten Mal hat sich nichts bewegt."""
        newest = None
        while (frame := self.pool.out(7)) is not None:
            if newest is not None:
                self._done(newest)
            newest = frame
        if newest is None:
            return False
        surface = newest.out(6)
        access = surface.ask("SurfaceAccess")
        texture = access.out(3, _iid("Texture"), types=(c_void_p,))
        access.release()
        surface.release()
        self._let_go()
        self._frame = (newest, texture)
        size = _Size()
        newest.call(8, byref(size), types=(c_void_p,))
        if size.width > 0 and size.height > 0 and (size.width, size.height) != (self.size.width, self.size.height):
            self.size = size  # das Fenster ist gewachsen oder geschrumpft: Die nächsten Bilder brauchen passenden Platz
            self.pool.call(6, self.graphics.winrt.pointer, BGRA8, BUFFERS, size, types=(c_void_p, c_int, c_int, _Size))
        return True

    @property
    def ready(self) -> bool:
        return self._frame is not None

    @staticmethod
    def _done(frame: _Com) -> None:
        closable = frame.ask("Closable")
        closable.call(6, checked=False)
        closable.release()
        frame.release()

    def _let_go(self) -> None:
        if self._frame is not None:
            frame, texture = self._frame
            self._frame = None
            texture.release()
            self._done(frame)

    def read(self, x: int, y: int, width: int, height: int, purpose: str = "") -> np.ndarray | None:
        """Ein Ausschnitt in echten Bildschirm-Pixeln als BGRA. Was außerhalb des Fensters liegt, ist schwarz."""
        if self._frame is None or width < 1 or height < 1:
            return None
        texture = self._frame[1]
        desc = _TextureDesc()
        texture.void(10, byref(desc), types=(c_void_p,))
        left, top = x - self.origin[0], y - self.origin[1]
        box = _Box(max(0, left), max(0, top), 0, min(desc.width, left + width), min(desc.height, top + height), 1)
        result = np.zeros((height, width, 4), np.uint8)
        if box.right <= box.left or box.bottom <= box.top:
            return result
        staging = self._target(purpose, width, height)
        self.graphics.context.void(46, staging.pointer, 0, 0, 0, 0, texture.pointer, 0, byref(box),
                          types=(c_void_p, c_uint, c_uint, c_uint, c_uint, c_void_p, c_uint, c_void_p))
        mapped = _Mapped()
        self.graphics.context.call(14, staging.pointer, 0, MAP_READ, 0, byref(mapped), types=(c_void_p, c_uint, c_uint, c_uint, c_void_p))
        try:
            wide, high = box.right - box.left, box.bottom - box.top
            raw = np.frombuffer((c_ubyte * (mapped.row * high)).from_address(mapped.data), np.uint8).reshape(high, mapped.row)
            column, row = box.left - left, box.top - top
            result[row:row + high, column:column + wide] = raw[:, :wide * 4].reshape(high, wide, 4)
        finally:
            self.graphics.context.void(15, staging.pointer, 0, types=(c_void_p, c_uint))
        return result

    def _target(self, purpose: str, width: int, height: int) -> _Com:
        known = self._staging.get(purpose)
        if known is not None:
            if known[1:] == (width, height):
                return known[0]
            known[0].release()
        desc = _TextureDesc(width, height, 1, 1, BGRA8, 1, 0, STAGING, 0, CPU_READ, 0)
        made = self.graphics.device.out(5, byref(desc), None, types=(c_void_p, c_void_p))
        self._staging[purpose] = (made, width, height)
        return made

    @property
    def purposes(self) -> list[str]:
        return list(self._staging)

    def forget(self, purpose: str) -> None:
        known = self._staging.pop(purpose, None)
        if known is not None:
            known[0].release()

    def close(self) -> None:
        try:
            self._let_go()
            for part in (self.session, self.pool):
                if part is not None:
                    closable = part.ask("Closable")
                    closable.call(6, checked=False)
                    closable.release()
        except OSError as exc:
            log.info("Aufnahme endete unsauber: %s", exc)
        for purpose in list(self._staging):
            self.forget(purpose)
        for part in reversed(self._parts):
            part.release()
        self._parts.clear()
        self.pool = self.session = None
