"""Best time to leave: the same routes, checked for other departure times.

A route's checkpoints and driver stops are all timed from the departure, so leaving Δ hours later
moves every ETA by exactly Δ (and every forecast hour too). Each departure option is therefore the
same routes judged against different forecast hours, with the usual risk and recommendation rules.

Options are hourly, up to WINDOW_H hours either side of the planned departure, never before now.
A safer departure is suggested only when the planned one has High, Severe or No Travel miles on the
route it would take. Among the options that reach the best result, the one closest to the planned
departure wins: every option takes exactly as long (same routes, same driving, and rest stops
depend only on hours driven), so travel time can't tell them apart. At equal distance the earlier
option wins, because it arrives sooner.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from trips.domain.recommendation import Recommendation
from trips.domain.risk import CheckpointRisk, RiskLevel
from trips.domain.route_totals import RouteTotals

WINDOW_H = 24
# Mile totals are sums of floats; differences below this are rounding, not a different count.
_EPSILON = 1e-6


def candidate_offsets(departure: datetime, now: datetime, window_h: int = WINDOW_H) -> list[int]:
    """Whole-hour shifts from the planned departure to check, never before now. Always has 0."""
    return [
        offset
        for offset in range(-window_h, window_h + 1)
        if offset == 0 or departure + timedelta(hours=offset) >= now
    ]


@dataclass(frozen=True)
class DepartureOption:
    offset_h: int
    departure: datetime
    recommendation: Recommendation
    totals: list[RouteTotals]  # per route, in route order
    risks: list[list[CheckpointRisk | None]]  # per route, aligned with its checkpoints

    @property
    def known(self) -> bool:
        """False when there's no forecast to judge this departure by."""
        return any(t.has_forecast for t in self.totals)

    @property
    def route_index(self) -> int | None:
        """The route this departure would take: the recommended one, or the safest when nothing
        can be recommended (every route has No Travel). None without any forecast."""
        if not self.known:
            return None
        if self.recommendation.route_index is not None:
            return self.recommendation.route_index
        return min(
            (i for i, t in enumerate(self.totals) if t.has_forecast),
            key=lambda i: _safety(self.totals[i]),
        )

    @property
    def safety(self) -> tuple[float, float, float]:
        """(No Travel miles, Severe miles, High miles) on the route taken: lower is safer."""
        return _safety(self.totals[self.route_index])

    @property
    def worst_level(self) -> RiskLevel | None:
        """The worst level on the route taken (None without any forecast)."""
        index = self.route_index
        if index is None:
            return None
        levels = [r.level for r in self.risks[index] if r is not None]
        return max(levels, default=None)


@dataclass(frozen=True)
class DepartureSuggestion:
    option: DepartureOption
    planned: DepartureOption


def suggest_departure(options: list[DepartureOption]) -> DepartureSuggestion | None:
    """A safer departure than the planned one (offset 0), or None if it's already clear of High
    and worse, or if no option in the window is safer."""
    planned = next((o for o in options if o.offset_h == 0), None)
    if planned is None or not planned.known or not _needs_better(planned):
        return None
    known = [o for o in options if o.known]
    best = min(o.safety for o in known)
    if not _safer(best, planned.safety):
        return None
    reaching_best = [o for o in known if not _safer(best, o.safety)]
    chosen = min(reaching_best, key=lambda o: (abs(o.offset_h), o.offset_h))
    return DepartureSuggestion(option=chosen, planned=planned)


def _safety(totals: RouteTotals) -> tuple[float, float, float]:
    return (totals.no_travel_mi, totals.severe_mi, totals.high_mi)


def _needs_better(option: DepartureOption) -> bool:
    return any(miles > _EPSILON for miles in option.safety)


def _safer(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    """True if `a` is safer than `b`, compared in order with a rounding tolerance."""
    for x, y in zip(a, b, strict=True):
        if x < y - _EPSILON:
            return True
        if x > y + _EPSILON:
            return False
    return False
