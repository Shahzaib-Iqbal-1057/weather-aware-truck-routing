from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone

from tests.conftest import FakeWeather
from tests.factories import make_route, path
from trips.domain.trip_request import TripRequest
from trips.domain.types import Place
from trips.domain.weather import forecast_hour, grid_point
from trips.providers.base import NoRouteError, ProviderError
from trips.services.plan_trip import plan_trip

START, END = (35.0, -100.0), (35.0, -96.0)
DIRECT = make_route(path(START, END), hours=4)
NORTH = make_route(path(START, (36.0, -98.0), END), hours=4.5)
SOUTH = make_route(path(START, (34.0, -98.0), END), hours=4.6)
DIRECT_COPY = make_route([(lat + 0.001, lon) for lat, lon in DIRECT.points], hours=4.05)


class FakeRouter:
    """Returns scripted responses in order and records each call."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def routes(self, origin, destination, **kwargs):
        self.calls.append(kwargs)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def routes_of(plan):
    return [planned.route for planned in plan.routes]


def make_trip(departure_utc: datetime | None = None) -> TripRequest:
    return TripRequest(
        origin=Place(label="Origin", lat=START[0], lon=START[1]),
        destination=Place(label="Destination", lat=END[0], lon=END[1]),
        departure_utc=departure_utc or timezone.now() + timedelta(hours=2),
        departure_timezone="America/Chicago",
        cargo_weight_lb=30_000,
        spacing_mi=10,
    )


def test_uses_the_first_response_when_it_has_three_distinct_routes():
    router = FakeRouter([SOUTH, DIRECT, NORTH, DIRECT_COPY])

    plan = plan_trip(make_trip(), router=router)

    assert routes_of(plan) == [DIRECT, NORTH, SOUTH]
    assert plan.notes == []
    assert len(router.calls) == 1
    assert router.calls[0]["max_alternatives"] == 3
    assert router.calls[0]["avoid_areas"] is None


def test_asks_for_detours_when_too_few_distinct_routes():
    router = FakeRouter([DIRECT, DIRECT_COPY], [NORTH], [SOUTH])

    plan = plan_trip(make_trip(), router=router)

    assert routes_of(plan) == [DIRECT, NORTH, SOUTH]
    assert len(router.calls) == 3
    first_detour, second_detour = router.calls[1], router.calls[2]
    assert first_detour["max_alternatives"] == 0
    assert len(first_detour["avoid_areas"]) == 1  # middle of the one chosen route
    assert first_detour["avoid_areas"][0].contains((35.0, -98.0))
    assert len(second_detour["avoid_areas"]) == 4  # thirds of both chosen routes


def test_keeps_going_when_a_detour_is_impossible_and_notes_the_shortfall():
    router = FakeRouter([DIRECT], NoRouteError("blocked"), [DIRECT_COPY])

    plan = plan_trip(make_trip(), router=router)

    assert routes_of(plan) == [DIRECT]
    assert plan.notes == [
        "Only 1 distinct truck route for this trip: the other options mostly use the same roads."
    ]


def test_no_route_at_all_is_raised():
    with pytest.raises(NoRouteError):
        plan_trip(make_trip(), router=FakeRouter(NoRouteError("ocean")))


def test_repeated_trips_are_served_from_cache():
    router = FakeRouter([DIRECT, NORTH, SOUTH])
    trip = make_trip()

    plan_trip(trip, router=router)
    plan_trip(trip, router=router)

    assert len(router.calls) == 1


def test_departure_in_the_recent_past_is_sent_as_now():
    router = FakeRouter([DIRECT, NORTH, SOUTH])

    plan_trip(make_trip(departure_utc=timezone.now() - timedelta(minutes=5)), router=router)

    assert router.calls[0]["depart_at"] > datetime.now(UTC)


def test_sends_a_standard_semi_with_cargo_plus_the_empty_truck_weight():
    router = FakeRouter([DIRECT, NORTH, SOUTH])

    plan_trip(make_trip(), router=router)  # 30,000 lb cargo

    vehicle = router.calls[0]["vehicle"]
    assert round(vehicle.weight_kg) == 29_484  # 65,000 lb gross
    assert vehicle.height_m == 4.12


def test_each_route_gets_checkpoints_from_the_trip_departure():
    trip = make_trip()
    plan = plan_trip(trip, router=FakeRouter([DIRECT, NORTH, SOUTH]))

    timeline = plan.routes[0].timeline
    assert timeline.checkpoints[0].eta == trip.departure_utc
    assert timeline.checkpoints[1].mile == 10
    assert timeline.arrival == trip.departure_utc + timedelta(hours=4)


def test_every_checkpoint_gets_the_forecast_for_its_eta():
    plan = plan_trip(make_trip(), router=FakeRouter([DIRECT, NORTH, SOUTH]))

    assert plan.weather_available
    for planned in plan.routes:
        assert len(planned.weather) == len(planned.timeline.checkpoints)
        for checkpoint, weather in zip(planned.timeline.checkpoints, planned.weather, strict=True):
            assert weather.hour - timedelta(hours=1) < checkpoint.eta <= weather.hour


def test_routes_are_still_returned_when_weather_fails():
    plan = plan_trip(
        make_trip(),
        router=FakeRouter([DIRECT, NORTH, SOUTH]),
        weather=FakeWeather(error=ProviderError("down")),
    )

    assert routes_of(plan) == [DIRECT, NORTH, SOUTH]
    assert not plan.weather_available
    assert all(w is None for planned in plan.routes for w in planned.weather)
    assert any("Weather is unavailable" in note for note in plan.notes)


def test_a_failed_detour_request_keeps_the_routes_already_found():
    router = FakeRouter([DIRECT, NORTH], ProviderError("HTTP 429"))

    plan = plan_trip(make_trip(), router=router)

    assert routes_of(plan) == [DIRECT, NORTH]
    assert plan.notes[0] == (
        "Only 2 distinct truck routes for this trip: "
        "the search for more routes failed, please try again shortly."
    )


def test_a_failed_detour_is_not_cached_so_the_next_plan_tries_again():
    trip = make_trip()
    plan_trip(trip, router=FakeRouter([DIRECT, NORTH], ProviderError("HTTP 429")))

    plan = plan_trip(trip, router=FakeRouter([DIRECT, NORTH], [SOUTH]))

    assert routes_of(plan) == [DIRECT, NORTH, SOUTH]


def test_each_checkpoint_gets_a_risk_level_from_its_rounded_weather():
    windy = FakeWeather(
        wind_mph=47.04, gust_mph=60.0
    )  # Severe wind; cargo 30,000 lb is not "> 30,000"

    plan = plan_trip(make_trip(), router=FakeRouter([DIRECT, NORTH, SOUTH]), weather=windy)

    first = plan.routes[0]
    assert first.weather[0].wind_mph == 47.0  # rounded once
    assert first.risk[0].level.label == "Severe"
    assert len(first.risk) == len(first.timeline.checkpoints)


def test_risk_is_unknown_when_weather_is_unavailable():
    plan = plan_trip(
        make_trip(),
        router=FakeRouter([DIRECT, NORTH, SOUTH]),
        weather=FakeWeather(error=ProviderError("down")),
    )
    assert all(risk is None for planned in plan.routes for risk in planned.risk)


def test_the_note_says_when_other_routes_were_too_slow():
    too_slow = make_route(path(START, (37.5, -98.0), END), hours=5.5)  # +37%
    plan = plan_trip(make_trip(), router=FakeRouter([DIRECT, too_slow], [], []))

    assert plan.notes == [
        "Only 1 distinct truck route for this trip: the other options are more than 25% slower."
    ]


def test_the_reason_survives_the_route_cache():
    too_slow = make_route(path(START, (37.5, -98.0), END), hours=5.5)
    trip = make_trip()
    plan_trip(trip, router=FakeRouter([DIRECT, too_slow], [], []))

    plan = plan_trip(trip, router=FakeRouter())  # served from cache

    assert "more than 25% slower" in plan.notes[0]


def test_routes_are_cached_apart_from_the_weather_cache(settings):
    from django.core.cache import caches

    trip = make_trip()
    plan_trip(trip, router=FakeRouter([DIRECT], [], []))
    caches["default"].clear()  # weather (and anything else on the default cache) is gone

    router = FakeRouter()
    plan = plan_trip(trip, router=router)

    assert router.calls == []  # the routes still came from their own store
    assert len(plan.routes) == 1
    # A small cap: a long trip's routes are ~2 MB with full geometry.
    assert settings.CACHES["routes"]["OPTIONS"]["MAX_ENTRIES"] == 50


def test_the_plan_includes_totals_and_a_recommendation():
    plan = plan_trip(make_trip(), router=FakeRouter([DIRECT, NORTH, SOUTH]))

    assert [p.id for p in plan.routes] == ["A", "B", "C"]
    assert plan.routes[0].totals.severe_mi == 0
    assert plan.recommendation.route_index == 0  # calm weather: the fastest
    assert "about the same on every route" in plan.recommendation.reason


def test_stormy_weather_on_every_route_means_no_recommendation():
    stormy = FakeWeather(wind_mph=56.0)  # No Travel for any load

    plan = plan_trip(make_trip(), router=FakeRouter([DIRECT, NORTH, SOUTH]), weather=stormy)

    assert plan.recommendation.route_index is None
    assert len(plan.routes) == 3  # still shown


class StormUntil(FakeWeather):
    """Rain heavy enough to be Severe (0.6 in/hr) for every hour before `clears`, calm after."""

    def __init__(self, clears):
        super().__init__()
        self.clears = clears

    def record(self, hour):
        calm = super().record(hour)
        return calm if hour > self.clears else replace(calm, rain_in_per_hr=0.6)


def whole_hour(moment: datetime) -> datetime:
    return moment.replace(minute=0, second=0, microsecond=0)


def test_suggests_the_closest_departure_after_which_the_storm_has_cleared():
    departure = whole_hour(timezone.now()) + timedelta(hours=3)
    # A 4-hour drive leaving at the planned time is in the storm until it clears, 2 h in.
    weather = StormUntil(clears=departure + timedelta(hours=2))

    plan = plan_trip(make_trip(departure), router=FakeRouter([DIRECT], [], []), weather=weather)

    assert plan.routes[0].totals.severe_mi > 0
    suggestion = plan.departure_suggestion
    # Leaving exactly when it clears still reads that hour's record, which describes the stormy
    # hour before it; one hour later every checkpoint is in calm weather.
    assert suggestion.option.offset_h == 3
    assert suggestion.option.safety == (0, 0, 0)
    assert len(weather.calls) == 1  # every departure option came from one lookup


def test_the_sweep_never_looks_before_now():
    departure = timezone.now() + timedelta(minutes=5)

    plan = plan_trip(make_trip(departure), router=FakeRouter([DIRECT], [], []))

    assert plan.departure_options[0].offset_h == 0
    assert plan.departure_options[-1].offset_h == 24
    assert plan.departure_suggestion is None  # calm weather: nothing to improve


def test_one_lookup_covers_a_day_either_side_at_the_same_locations():
    departure = whole_hour(timezone.now()) + timedelta(hours=30)
    weather = FakeWeather()

    plan = plan_trip(make_trip(departure), router=FakeRouter([DIRECT], [], []), weather=weather)

    checkpoints = plan.routes[0].timeline.checkpoints
    [call] = weather.calls
    assert sorted(call["points"]) == sorted({grid_point(c.position) for c in checkpoints})
    assert call["start"] == forecast_hour(checkpoints[0].eta) - timedelta(hours=24)
    assert call["end"] == forecast_hour(checkpoints[-1].eta) + timedelta(hours=24)
