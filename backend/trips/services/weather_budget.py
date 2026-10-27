"""Keeps the app inside Open-Meteo's free-tier limits, across all users.

The free tier allows 600 locations per minute, 5,000 per hour and 10,000 per day, and every
location in a batched request counts. All weather fetches pass through one budget: a request that
would overflow the minute waits until enough of it has freed up; one that would overflow the hour
or day is refused, and the app shows weather as unavailable instead of failing outright.

The limits are counted over sliding windows (the last 60 seconds, the last hour, the last 24
hours), not calendar minutes. Open-Meteo refused a request that a calendar-minute count allowed:
550 locations at :35 and more at :00 of the next minute are two different calendar minutes, but
the same 60 seconds.

Counts are kept in this process's memory, so the app runs as a single server process. With a paid
key (no limits) there is no budget at all.
"""

import threading
import time
from collections import deque
from collections.abc import Callable

from django.conf import settings

from trips.providers.base import ProviderError

MINUTE, HOUR, DAY = 60, 3600, 86_400
# Wait this much longer than the window strictly needs, so clock jitter never lands us early.
SAFETY_S = 0.5


class WeatherBudgetExceeded(ProviderError):
    """The minute's allowance did not free up in time: worth retrying shortly."""


class WeatherAllowanceUsedUp(WeatherBudgetExceeded):
    """The hourly or daily allowance is used up: retrying soon will not help."""


class WeatherBudget:
    def __init__(
        self,
        *,
        per_minute: int,
        per_hour: int,
        per_day: int,
        max_wait_s: float = 65,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.limits = {MINUTE: per_minute, HOUR: per_hour, DAY: per_day}
        self.max_wait_s = max_wait_s
        self._clock, self._sleep = clock, sleep
        self._used: deque[tuple[float, int]] = deque()  # (time, locations), oldest first
        self._lock = threading.Lock()

    @property
    def batch_limit(self) -> int:
        """Most locations one request may ask for and still fit in a minute."""
        return self.limits[MINUTE]

    def acquire(self, locations: int) -> None:
        """Reserve `locations`, waiting for the minute to free up if needed."""
        if locations > self.batch_limit:
            raise ValueError(f"Split requests to at most {self.batch_limit} locations.")
        waited = 0.0
        while True:
            # The lock is held only to check and record, never while sleeping, so other
            # requests (and remaining_today) are not stuck behind one that waits.
            with self._lock:
                now = self._clock()
                self._forget_old(now)
                for window in (DAY, HOUR):
                    if self._count(window, now) + locations > self.limits[window]:
                        period = "daily" if window == DAY else "hourly"
                        raise WeatherAllowanceUsedUp(f"The {period} weather allowance is used up.")
                wait = self._wait_for_minute(locations, now)
                if wait == 0:
                    self._used.append((now, locations))
                    return
            if waited + wait > self.max_wait_s:
                raise WeatherBudgetExceeded("The weather service is busy; try again shortly.")
            self._sleep(wait)
            waited += wait

    def fill_minute(self) -> None:
        """Count the current minute as full: the service said so, whatever our count says."""
        with self._lock:
            now = self._clock()
            free = self.limits[MINUTE] - self._count(MINUTE, now)
            if free > 0:
                self._used.append((now, free))

    def remaining_today(self) -> int:
        with self._lock:
            now = self._clock()
            self._forget_old(now)
            return self.limits[DAY] - self._count(DAY, now)

    def _count(self, window: int, now: float) -> int:
        return sum(n for at, n in self._used if at > now - window)

    def _wait_for_minute(self, locations: int, now: float) -> float:
        """Seconds until `locations` more fit in the last 60 seconds (0 if they fit now)."""
        excess = self._count(MINUTE, now) + locations - self.limits[MINUTE]
        if excess <= 0:
            return 0.0
        # The oldest use inside the minute leaves the window first.
        for at, n in self._used:
            if at <= now - MINUTE:
                continue
            excess -= n
            if excess <= 0:
                return at + MINUTE - now + SAFETY_S
        return MINUTE  # unreachable: a single request never exceeds the minute on its own

    def _forget_old(self, now: float) -> None:
        while self._used and self._used[0][0] <= now - DAY:
            self._used.popleft()


_budget: WeatherBudget | None = None


def get_budget() -> WeatherBudget | None:
    """The shared budget, or None with a paid key (no limits)."""
    global _budget
    if settings.OPEN_METEO_API_KEY:
        return None
    if _budget is None:
        _budget = WeatherBudget(**settings.OPEN_METEO_FREE_LIMITS)
    return _budget
