"""Liquid Glass auf der Grafikkarte, für bewegte Hintergründe: dieselbe Rechnung wie core/glass.py, nur viele Male in der
Sekunde. Läuft in einem eigenen Faden (ui/glass_live.py), ohne Fenster: Bild hinein, fertige Glasplatten heraus.

OpenGL wird direkt über ctypes gerufen. Das gibt den Python-Lock frei, solange die Grafikkarte arbeitet, und PyOpenGL muss
nicht mit ins Programm."""
from __future__ import annotations

import ctypes
from ctypes import c_char_p, c_float, c_int, c_uint, c_void_p
from dataclasses import dataclass

import numpy as np

from core.glass import BLUR_STEP, SHADOW_ROOM

TEXTURE, RGBA, BGRA, RGBA8, BYTE = 0x0DE1, 0x1908, 0x80E1, 0x8058, 0x1401
FRAMEBUFFER, ATTACHMENT, COMPLETE = 0x8D40, 0x8CE0, 0x8CD5
MIN_FILTER, MAG_FILTER, WRAP_S, WRAP_T = 0x2801, 0x2800, 0x2802, 0x2803
LINEAR, LINEAR_MIPMAP, CLAMP = 0x2601, 0x2703, 0x812F
VERTEX, FRAGMENT, COMPILED, LINKED = 0x8B31, 0x8B30, 0x8B81, 0x8B82
STRIP = 0x0005
SIGMA = 20
MOST_TEXTURES = 48  # vier je Fenstergröße

QUAD = """#version 330
out vec2 at;
void main() {
    at = vec2(gl_VertexID & 1, gl_VertexID >> 1);
    gl_Position = vec4(at * 2.0 - 1.0, 0.0, 1.0);
}"""

BLUR = """#version 330
in vec2 at; out vec4 color;
uniform sampler2D source; uniform vec2 step_; uniform float spread; uniform float level;
void main() {
    vec3 sum = vec3(0.0); float all = 0.0;
    int reach = int(max(1.0, floor(spread * 2.5 + 0.5)));
    for (int i = -reach; i <= reach; i++) {
        float w = exp(-0.5 * float(i * i) / (spread * spread));
        sum += w * textureLod(source, at + step_ * float(i), level).rgb; all += w;
    }
    color = vec4(sum / all, 1.0);
}"""

# glas.frag aus Hydra AI
GLASS = """#version 330
in vec2 at; out vec4 color;
uniform sampler2D sharp_, soft_;
uniform vec4 area;    // Platte im Hintergrundbild, in echten Pixeln
uniform vec2 scene;   // Größe des Hintergrundbilds
uniform vec4 tint;    // Glasfarbe 0-1 und Deckkraft
uniform vec4 form;    // Radius, Tiefe, Überstand, Skalierung des Bildschirms
float dist(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + r;
    return min(max(q.x, q.y), 0.0) + length(max(q, 0.0)) - r;
}
vec3 look(vec2 p, vec2 size, float clear) {
    vec2 uv = (area.xy + clamp(p / size + 0.5, 0.0, 1.0) * area.zw) / scene;
    return mix(texture(soft_, uv).rgb, textureLod(sharp_, uv, 0.0).rgb, clear);
}
void main() {
    vec2 size = area.zw / form.w; float room = form.z;
    vec2 p = at * (size + 2.0 * room) - room - size * 0.5, b = size * 0.5;
    float r = min(form.x, min(b.x, b.y)), d = dist(p, b, r);
    float inside = 1.0 - smoothstep(-0.75, 0.75, d), shade = 0.0;
    if (room > 0.0) shade = 0.34 * pow(1.0 - smoothstep(-8.0, room - 7.0, dist(p - vec2(0.0, 7.0), b, r)), 2.0);
    float depth = min(form.y, min(b.x, b.y)), t = clamp(1.0 + d / depth, 0.0, 1.0);
    vec2 e = vec2(0.75, 0.0);
    vec2 n = vec2(dist(p + e.xy, b, r) - dist(p - e.xy, b, r), dist(p + e.yx, b, r) - dist(p - e.yx, b, r));
    n /= max(length(n), 1e-4);
    float bulge = 1.0 - sqrt(max(1.0 - t * t, 0.0)), clear = smoothstep(0.05, 0.7, t);
    vec2 push = -n * bulge * depth * 2.1;
    vec3 c = vec3(look(p + push * 0.90, size, clear).r, look(p + push, size, clear).g, look(p + push * 1.12, size, clear).b);
    c = mix(c, tint.rgb, tint.a * (1.0 - 0.55 * bulge));
    float toward = dot(n, normalize(vec2(-0.55, -0.83)));
    c += smoothstep(-2.4, -0.9, d) * (0.10 + 0.55 * pow(max(toward, 0.0), 1.6) + 0.30 * pow(max(-toward, 0.0), 3.0));
    c += 0.10 * bulge * max(toward, 0.0) + 0.035 * (1.0 - smoothstep(0.0, 0.5, p.y / size.y + 0.5));
    float alpha = inside + (1.0 - inside) * shade;
    color = vec4(min(clamp(c, 0.0, 1.0) * inside, alpha), alpha);
}"""

_SIGNATURES = {  # Name: Argumente, dahinter bei Bedarf die Rückgabe
    "glGenTextures": (c_int, c_void_p), "glDeleteTextures": (c_int, c_void_p), "glBindTexture": (c_uint, c_uint),
    "glTexParameteri": (c_uint, c_uint, c_int), "glPixelStorei": (c_uint, c_int), "glActiveTexture": (c_uint,),
    "glTexImage2D": (c_uint, c_int, c_int, c_int, c_int, c_int, c_uint, c_uint, c_void_p),
    "glTexSubImage2D": (c_uint, c_int, c_int, c_int, c_int, c_int, c_uint, c_uint, c_void_p),
    "glGenerateMipmap": (c_uint,), "glGenFramebuffers": (c_int, c_void_p), "glBindFramebuffer": (c_uint, c_uint),
    "glFramebufferTexture2D": (c_uint, c_uint, c_uint, c_uint, c_int), "glViewport": (c_int, c_int, c_int, c_int),
    "glDrawArrays": (c_uint, c_int, c_int), "glReadPixels": (c_int, c_int, c_int, c_int, c_uint, c_uint, c_void_p),
    "glShaderSource": (c_uint, c_int, c_void_p, c_void_p), "glCompileShader": (c_uint,), "glAttachShader": (c_uint, c_uint),
    "glGetShaderiv": (c_uint, c_uint, c_void_p), "glGetProgramiv": (c_uint, c_uint, c_void_p), "glLinkProgram": (c_uint,),
    "glGetShaderInfoLog": (c_uint, c_int, c_void_p, c_void_p), "glUseProgram": (c_uint,), "glUniform1i": (c_int, c_int),
    "glUniform1f": (c_int, c_float), "glUniform2f": (c_int, c_float, c_float), "glGenVertexArrays": (c_int, c_void_p),
    "glUniform4f": (c_int, c_float, c_float, c_float, c_float), "glBindVertexArray": (c_uint,), "glDisable": (c_uint,),
}
_RETURNING = {"glCreateShader": (c_uint, c_uint), "glCreateProgram": (c_uint,), "glCheckFramebufferStatus": (c_uint, c_uint),
              "glGetUniformLocation": (c_int, c_uint, c_char_p), "glGetError": (c_uint,)}


@dataclass(frozen=True)
class Plate:
    """Eine Glasplatte: Lage im Hintergrundbild (echte Pixel), Form und Farbe wie bei core.glass.plate."""
    x: int
    y: int
    width: int
    height: int
    radius: float
    depth: float
    ink: tuple[int, int, int]
    strength: float
    shadow: bool


def pack(plates: list[Plate], ratio: float) -> tuple[list[tuple[int, int, int, int]], int, int]:
    """Ordnet die Platten (samt Schatten) in einem gemeinsamen Bild an, zeilenweise. -> Plätze, Breite, Höhe."""
    room = round(SHADOW_ROOM * ratio)
    sizes = [(p.width + 2 * room * p.shadow, p.height + 2 * room * p.shadow) for p in plates]
    wide = max((w for w, _h in sizes), default=1)
    spots, x, y, row = [], 0, 0, 0
    for w, h in sizes:
        if x and x + w > wide:
            x, y, row = 0, y + row, 0
        spots.append((x, y, w, h))
        x, row = x + w, max(row, h)
    return spots, wide, y + row


class GlassRenderer:
    """Gehört dem Faden, der es anlegt. Wirft RuntimeError, wenn die Grafikkarte nicht mitspielt."""

    def __init__(self, surface):
        from PySide6.QtGui import QOpenGLContext
        self.context = QOpenGLContext()
        self.context.setFormat(surface.requestedFormat())
        if not self.context.create() or not self.context.makeCurrent(surface):
            raise RuntimeError("kein OpenGL")
        for name, arguments in _SIGNATURES.items():
            setattr(self, name[2:], self._function(name, None, arguments))
        for name, (result, *arguments) in _RETURNING.items():
            setattr(self, name[2:], self._function(name, result, arguments))
        self._textures: dict[tuple[str, int, int], int] = {}
        self._frame = self._new(self.GenFramebuffers)
        self.BindVertexArray(self._new(self.GenVertexArrays))
        self._blur, self._glass = self._program(BLUR), self._program(GLASS)
        for off in (0x0BE2, 0x0B71, 0x0B44, 0x0C11, 0x8DB9):  # Blend, Tiefe, Rückseiten, Schere, sRGB
            self.Disable(off)
        self.PixelStorei(0x0CF5, 4)

    def _function(self, name: str, result, arguments):
        address = self.context.getProcAddress(name.encode())
        address = int(address or 0)
        if not address:
            raise RuntimeError(f"{name} fehlt")
        return ctypes.CFUNCTYPE(result, *arguments)(address)

    @staticmethod
    def _new(make) -> int:
        number = c_uint(0)
        make(1, ctypes.byref(number))
        return number.value

    def _program(self, fragment: str) -> tuple[int, dict]:
        program, done = self.CreateProgram(), c_int(0)
        for kind, text in ((VERTEX, QUAD), (FRAGMENT, fragment)):
            shader = self.CreateShader(kind)
            source = c_char_p(text.encode())
            self.ShaderSource(shader, 1, ctypes.byref(source), None)
            self.CompileShader(shader)
            self.GetShaderiv(shader, COMPILED, ctypes.byref(done))
            if not done.value:
                message = ctypes.create_string_buffer(2000)
                self.GetShaderInfoLog(shader, 2000, None, message)
                raise RuntimeError(message.value.decode(errors="replace"))
            self.AttachShader(program, shader)
        self.LinkProgram(program)
        self.GetProgramiv(program, LINKED, ctypes.byref(done))
        if not done.value:
            raise RuntimeError("Shader passen nicht zusammen")
        names = [name for name in ("source", "step_", "spread", "level", "sharp_", "soft_", "area", "scene", "tint", "form") if name in fragment]
        return program, {name: self.GetUniformLocation(program, name.encode()) for name in names}

    def _texture(self, name: str, width: int, height: int, mipmaps: bool = False) -> int:
        """Eine Textur je Zweck und Größe, die zuletzt gebrauchten bleiben. Danach gebunden."""
        key = (name, width, height)
        number = self._textures.pop(key, 0)
        if number:
            self._textures[key] = number
            self.BindTexture(TEXTURE, number)
            return number
        while len(self._textures) >= MOST_TEXTURES:
            oldest = c_uint(self._textures.pop(next(iter(self._textures))))
            self.DeleteTextures(1, ctypes.byref(oldest))
        number = self._textures[key] = self._new(self.GenTextures)
        self.BindTexture(TEXTURE, number)
        self.TexImage2D(TEXTURE, 0, RGBA8, width, height, 0, RGBA, BYTE, None)
        self.TexParameteri(TEXTURE, MIN_FILTER, LINEAR_MIPMAP if mipmaps else LINEAR)
        for option, value in ((MAG_FILTER, LINEAR), (WRAP_S, CLAMP), (WRAP_T, CLAMP)):
            self.TexParameteri(TEXTURE, option, value)
        return number

    def _into(self, texture: int, width: int, height: int) -> None:
        self.BindFramebuffer(FRAMEBUFFER, self._frame)
        self.FramebufferTexture2D(FRAMEBUFFER, ATTACHMENT, TEXTURE, texture, 0)
        self.Viewport(0, 0, width, height)

    def render(self, scene: np.ndarray, plates: list[Plate], ratio: float) -> tuple[np.ndarray, list[tuple[int, int, int, int]]]:
        """`scene`: Hintergrund als BGRA (Zeilen von oben). -> gemeinsames Bild (BGRA, vormultipliziert) und die Plätze darin."""
        height, width = scene.shape[:2]
        if not scene.flags.c_contiguous:
            scene = np.ascontiguousarray(scene)
        self.ActiveTexture(0x84C0)
        sharp = self._texture("sharp", width, height, mipmaps=True)
        self.TexSubImage2D(TEXTURE, 0, 0, 0, width, height, BGRA, BYTE, scene.ctypes.data)
        self.GenerateMipmap(TEXTURE)
        step = max(1, round(BLUR_STEP * ratio))
        small = (max(1, -(-width // step)), max(1, -(-height // step)))
        program, at = self._blur
        self.UseProgram(program)
        self.Uniform1i(at["source"], 0)
        self.Uniform1f(at["spread"], SIGMA * ratio / step)
        source = sharp
        for name, level, way in (("half", float(np.log2(step)), (1 / small[0], 0)), ("soft", 0.0, (0, 1 / small[1]))):
            target = self._texture(name, *small)
            self._into(target, *small)
            self.BindTexture(TEXTURE, source)
            self.Uniform1f(at["level"], level)
            self.Uniform2f(at["step_"], *way)
            self.DrawArrays(STRIP, 0, 4)
            source = target
        spots, wide, high = pack(plates, ratio)
        out = self._texture("out", wide, high)
        self._into(out, wide, high)
        if self.CheckFramebufferStatus(FRAMEBUFFER) != COMPLETE:
            raise RuntimeError("Zielbild passt nicht auf die Grafikkarte")
        self.BindTexture(TEXTURE, sharp)
        self.ActiveTexture(0x84C1)
        self.BindTexture(TEXTURE, source)
        self.ActiveTexture(0x84C0)
        program, at = self._glass
        self.UseProgram(program)
        self.Uniform1i(at["sharp_"], 0)
        self.Uniform1i(at["soft_"], 1)
        self.Uniform2f(at["scene"], width, height)
        for plate, spot in zip(plates, spots):
            room = round(SHADOW_ROOM * ratio) / ratio if plate.shadow else 0
            self.Viewport(*spot)
            self.Uniform4f(at["area"], plate.x, plate.y, plate.width, plate.height)
            self.Uniform4f(at["tint"], *(part / 255 for part in plate.ink), plate.strength)
            self.Uniform4f(at["form"], plate.radius, plate.depth, room, ratio)
            self.DrawArrays(STRIP, 0, 4)
        result = np.empty((high, wide, 4), np.uint8)
        self.ReadPixels(0, 0, wide, high, BGRA, BYTE, result.ctypes.data)
        if error := self.GetError():
            raise RuntimeError(f"OpenGL-Fehler {error:#x}")
        return result, spots

    def close(self) -> None:
        self.context.doneCurrent()
