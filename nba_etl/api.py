"""A polite wrapper around nba_api: throttles requests and retries failures.

stats.nba.com is unofficial and rate-limits aggressive clients, so every call
goes through NbaClient.fetch(), which waits between requests and backs off
exponentially when a request times out or returns garbage.
"""

from __future__ import annotations

import logging
import random
import time
from typing import Any

import pandas as pd
from requests.exceptions import RequestException

log = logging.getLogger(__name__)


class NbaApiError(RuntimeError):
    """Raised when an endpoint still fails after every retry."""


class NbaClient:
    def __init__(self, delay: float = 0.6, timeout: int = 60, max_retries: int = 5):
        self.delay = delay
        self.timeout = timeout
        self.max_retries = max_retries
        self.calls = 0
        self._last_call = 0.0

    def _wait_turn(self) -> None:
        elapsed = time.monotonic() - self._last_call
        if elapsed < self.delay:
            time.sleep(self.delay - elapsed)

    def fetch(self, endpoint: type, **params: Any) -> list[pd.DataFrame]:
        """Call an nba_api endpoint class and return all of its result sets."""
        name = endpoint.__name__
        for attempt in range(1, self.max_retries + 1):
            self._wait_turn()
            try:
                self.calls += 1
                result = endpoint(timeout=self.timeout, **params)
                return result.get_data_frames()
            except (RequestException, ValueError, KeyError) as exc:
                # ValueError/KeyError: the API sometimes returns an HTML error
                # page or a truncated JSON body instead of real data.
                if attempt == self.max_retries:
                    raise NbaApiError(f"{name}{params} failed: {exc}") from exc
                backoff = min(2**attempt, 60) + random.uniform(0, 1)
                log.warning(
                    "%s failed (attempt %d/%d): %s; retrying in %.0fs",
                    name, attempt, self.max_retries, exc, backoff,
                )
                time.sleep(backoff)
            finally:
                self._last_call = time.monotonic()
        raise AssertionError("unreachable")
