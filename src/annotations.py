"""Constantes de color y utilidades para spans/anotaciones sobre PDF."""
from __future__ import annotations

import json
from dataclasses import dataclass


COLORS = {
    "yellow": (255, 235, 59), "green": (129, 230, 129), "blue": (128, 200, 255),
    "pink": (255, 150, 200), "orange": (255, 184, 108),
}

COLOR_NAMES = {"yellow": "Amarillo", "green": "Verde", "blue": "Azul",
               "pink": "Rosa", "orange": "Naranja"}

def union_rect(a, b):
    import pymupdf  # noqa: PLC0415
    return pymupdf.Rect(min(a.x0, b.x0), min(a.y0, b.y0), max(a.x1, b.x1), max(a.y1, b.y1))

def join_words(words):
    out = ""
    for w in words:
        if out.endswith("-") and len(out) > 1 and w[:1].islower():
            out = out[:-1] + w
        else:
            out = f"{out} {w}" if out else w
    return out

def spans_to_json(spans):
    return json.dumps({str(p): [[r.x0, r.y0, r.x1, r.y1] for r in rs] for p, rs in spans.items()})

def spans_from_json(text):
    import pymupdf  # noqa: PLC0415
    try:
        return {int(p): [pymupdf.Rect(*t) for t in rs] for p, rs in json.loads(text or "{}").items()}
    except Exception:
        return {}


@dataclass
class Ann:
    id: int
    kind: str          # highlight | underline | strike
    color: str
    text: str
    note: str
    frac: float        # posición relativa en el documento (0–1)
    fontsize: float    # tamaño de letra con el que se creó (EPUB/MOBI/…)
    spans: dict        # página -> [Rect] en la maquetación actual
