"""Tiny JSON-file store: one student profile + its current plan."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from models import State

DATA_DIR = Path(os.getenv("DATA_DIR", Path(__file__).resolve().parents[1] / "data"))
STATE_FILE = DATA_DIR / "state.json"
_lock = threading.Lock()


def load_state() -> State:
    with _lock:
        if not STATE_FILE.exists():
            return State()
        try:
            return State.model_validate_json(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:  # corrupt file: start fresh rather than crash the demo
            return State()


def save_state(state: State) -> None:
    with _lock:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state.model_dump(mode="json"), indent=2), encoding="utf-8")
        tmp.replace(STATE_FILE)


def clear_state() -> None:
    with _lock:
        if STATE_FILE.exists():
            STATE_FILE.unlink()
