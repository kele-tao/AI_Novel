"""
Thread-safe JSON-backed usage counter.

Tracks prompt + completion tokens per day, and computes cost when a
price-per-1k-tokens has been configured (see config.PRICING).
"""
import json
import os
import threading
from datetime import datetime
from typing import Tuple

from ..config import PRICING


class TokenTracker:
    def __init__(self, filepath: str):
        self.filepath = filepath
        self.lock = threading.Lock()
        self.stats = self._load()

    def _load(self) -> dict:
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (IOError, json.JSONDecodeError):
                pass
        return {"total_prompt_tokens": 0, "total_completion_tokens": 0, "daily_stats": {}}

    def _save(self) -> None:
        with open(self.filepath, "w", encoding="utf-8") as f:
            json.dump(self.stats, f, indent=2)

    def update(self, prompt_tokens: int, completion_tokens: int) -> None:
        with self.lock:
            today = datetime.utcnow().strftime("%Y-%m-%d")
            self.stats["total_prompt_tokens"] += prompt_tokens
            self.stats["total_completion_tokens"] += completion_tokens
            bucket = self.stats["daily_stats"].setdefault(
                today, {"prompt_tokens": 0, "completion_tokens": 0}
            )
            bucket["prompt_tokens"] += prompt_tokens
            bucket["completion_tokens"] += completion_tokens
            self._save()

    def get_stats(self) -> dict:
        with self.lock:
            return dict(self.stats)

    def estimate_cost(self) -> Tuple[float, str]:
        """
        Return (cost, currency). Uses PRICING["prompt_per_1k"] and
        PRICING["completion_per_1k"] from config.
        """
        with self.lock:
            p = self.stats["total_prompt_tokens"]
            c = self.stats["total_completion_tokens"]
        cost = (p / 1000.0) * PRICING["prompt_per_1k"] + (c / 1000.0) * PRICING["completion_per_1k"]
        return cost, PRICING["currency"]
