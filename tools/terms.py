"""Glossary loading + the "leave this unit in English" predicate."""
from __future__ import annotations

import json
import re
from pathlib import Path

GLOSSARY_PATH = Path(__file__).resolve().parent.parent / "glossary.json"
_ENTITY = re.compile(r"&[a-zA-Z]+;")
_SLOT = re.compile(r"⟦\d+⟧")


def load():
    g = json.loads(GLOSSARY_PATH.read_text(encoding="utf-8"))
    return g.get("terms", {}), g.get("do_not_translate", [])


def _norm(s: str) -> str:
    s = _SLOT.sub(" ", s)
    s = _ENTITY.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def make_skip(dnt: list[str]):
    """True = keep this unit as-is (do not translate)."""
    dnt_norm = [d.strip().lower() for d in dnt if d.strip()]

    def skip(unit) -> bool:
        plain = _norm(unit.protected)
        if not plain:
            return True
        if plain in dnt_norm:
            return True
        toks = plain.split()
        # brand fragment: e.g. alt="V">aultwarden  →  unit text "aultwarden".
        # Only single-word DNT terms count, otherwise "Admin" would be swallowed
        # by "Vaultwarden Admin".
        single = [d for d in dnt_norm if " " not in d]
        if len(toks) <= 2 and all(
            any(t == d or (len(t) >= 4 and t in d) or (len(d) >= 4 and d in t) for d in single)
            for t in toks
        ):
            return True
        return False

    return skip
