from datetime import UTC, datetime, timedelta

from trips.domain.departure import DepartureOption, candidate_offsets, suggest_departure
from trips.domain.recommendation import recommend
from trips.domain.risk import CheckpointRisk, RiskLevel
from trips.domain.route_totals import RouteTotals

PLANNED = datetime(2026, 12, 10, 14, tzinfo=UTC)
L, H, S, N = RiskLevel.LOW, RiskLevel.HIGH, RiskLevel.SEVERE, RiskLevel.NO_TRAVEL


def risk(level):
    return CheckpointRisk(level=level, wind=level, rain=L, snow=L, reasons=[])


def totals(severe=0.0, high=0.0, no_travel=0.0, hours=5.0, known=True):
    return RouteTotals(
        length_mi=300,
        trip_s=hours * 3600,
        severe_mi=severe,
        high_mi=high,
        no_travel_mi=no_travel,
        unknown_mi=0 if known else 300,
        average_risk=(severe * 3 + high * 2 + no_travel * 4) / 300 if known else None,
    )


def option(offset, *routes, levels=None):
    """One departure option. `routes` are each route's totals; `levels` its checkpoint levels."""
    routes = list(routes)
    return DepartureOption(
        offset_h=offset,
        departure=PLANNED + timedelta(hours=offset),
        recommendation=recommend(routes, ["A", "B", "C"][: len(routes)], spacing_mi=10),
        totals=routes,
        risks=[[risk(lv) for lv in (levels or [L])] for _ in routes],
    )


def test_offsets_cover_a_day_either_side_but_never_the_past():
    now = PLANNED - timedelta(hours=3, minutes=30)
    offsets = candidate_offsets(PLANNED, now)
    assert offsets[0] == -3 and offsets[-1] == 24 and 0 in offsets


def test_a_leave_now_trip_only_looks_later():
    assert candidate_offsets(PLANNED, PLANNED + timedelta(minutes=5))[0] == 0


def test_no_suggestion_when_the_planned_departure_is_already_clear():
    options = [option(0, totals(), totals(hours=6)), option(2, totals(), totals(hours=6))]
    assert suggest_departure(options) is None


def test_no_suggestion_when_nothing_in_the_window_is_safer():
    options = [
        option(0, totals(severe=10)),
        option(3, totals(severe=10)),
        option(5, totals(severe=20)),
    ]
    assert suggest_departure(options) is None


def test_suggests_the_closest_departure_that_reaches_the_best_result():
    options = [
        option(-6, totals()),  # just as safe as +2, but further from the plan
        option(0, totals(severe=40)),
        option(1, totals(high=10)),  # better, but not the best available
        option(2, totals()),
        option(9, totals()),
    ]

    suggestion = suggest_departure(options)

    assert suggestion.option.offset_h == 2
    assert suggestion.planned.offset_h == 0


def test_at_equal_distance_the_earlier_departure_wins():
    options = [option(-2, totals()), option(0, totals(severe=40)), option(2, totals())]
    assert suggest_departure(options).option.offset_h == -2


def test_no_travel_is_worse_than_any_number_of_severe_miles():
    options = [
        option(0, totals(no_travel=10)),
        option(1, totals(severe=60)),
        option(8, totals(severe=10)),
    ]
    assert suggest_departure(options).option.offset_h == 8


def test_departures_without_a_forecast_are_never_suggested():
    options = [
        option(0, totals(severe=40)),
        option(1, totals(known=False)),
        option(4, totals(high=5)),
    ]
    assert suggest_departure(options).option.offset_h == 4


def test_the_route_taken_is_the_recommended_one():
    planned = option(0, totals(severe=40, hours=5), totals(high=10, hours=6))
    assert planned.route_index == 1  # B: fewer Severe miles
    assert planned.safety == (0, 0, 10)


def test_when_every_route_has_no_travel_the_safest_one_is_taken():
    planned = option(0, totals(no_travel=30), totals(no_travel=10), levels=[L, N])
    assert planned.recommendation.route_index is None
    assert planned.route_index == 1
    assert planned.worst_level == N
