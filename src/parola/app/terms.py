"""The person's own glossary entries, next to the calls (decision 0061).

Terms learned from corrections are recomputed from the calls' edit logs (``parola.learned``,
decision 0025). This file keeps only what no log can say: the terms the person wrote in the
glossary ("Fibonacci", suggested from the first time it is heard) and the learned ones they
dismissed as "not a term" ("dimmelo"). ``<calls folder>/glossary.json``, private like the calls.
Nothing here ever reaches the speech model: the glossary only suggests, the person decides.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

FILE = "glossary.json"
MAX_TERM = 60


class TermError(ValueError):
    pass


def _key(text: str) -> str:
    from parola.learned import _letters

    return _letters(text)


def clean_term(text: str) -> str:
    text = " ".join(text.split())
    if not text or not _key(text):
        raise TermError("a term needs at least one letter or digit")
    if len(text) > MAX_TERM:
        raise TermError(f"a term is at most {MAX_TERM} characters")
    return text


class TermList:
    def __init__(self, folder: Path) -> None:
        self.path = folder / FILE
        self._lock = threading.Lock()

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"added": [], "dismissed": []}
        except (OSError, ValueError) as e:
            # Never overwrite a file that cannot be read: the person's terms would be lost.
            raise TermError(f"{FILE} is not readable: {e}") from e
        return {"added": [str(t) for t in data.get("added", [])],
                "dismissed": [str(t) for t in data.get("dismissed", [])]}  # fmt: skip

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{FILE}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)  # a crash mid-write leaves the old file whole

    def read(self) -> tuple[list[str], list[str]]:
        """(added, dismissed); an unreadable file reads as empty, the calls still work."""
        try:
            data = self._read()
        except TermError:
            return [], []
        return data["added"], data["dismissed"]

    def signature(self) -> float | None:
        try:
            return self.path.stat().st_mtime
        except FileNotFoundError:
            return None

    def add(self, text: str) -> None:
        """Write ``text`` in the glossary (a new spelling replaces one with the same letters),
        and take it back if it had been dismissed."""
        text = clean_term(text)
        key = _key(text)
        with self._lock:
            data = self._read()
            data["added"] = [t for t in data["added"] if _key(t) != key] + [text]
            data["dismissed"] = [t for t in data["dismissed"] if _key(t) != key]
            self._write(data)

    def remove(self, text: str, learned: bool) -> None:
        """Out of the glossary. A term the corrections taught (``learned``) is also dismissed,
        or the next correction would bring it back."""
        key = _key(text)
        if not key:
            raise TermError("no such term")
        with self._lock:
            data = self._read()
            data["added"] = [t for t in data["added"] if _key(t) != key]
            if learned and all(_key(t) != key for t in data["dismissed"]):
                data["dismissed"].append(" ".join(text.split()))
            self._write(data)
