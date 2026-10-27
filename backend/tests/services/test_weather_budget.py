import pytest

from trips.services.weather_budget import (
    WeatherAllowanceUsedUp,
    WeatherBudget,
    WeatherBudgetExceeded,
)


class Clock:
    def __init__(self, start=1_000_040.0):  # 1,000,020 is a whole minute, so this is 20 s in
        self.now = start
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def budget(clock, **limits):
    values = {"per_minute": 100, "per_hour": 1_000, "per_day": 2_000} | limits
    return WeatherBudget(**values, clock=clock, sleep=clock.sleep)


def test_requests_within_the_minute_go_straight_through():
    clock = Clock()
    b = budget(clock)
    b.acquire(60)
    b.acquire(40)
    assert clock.slept == []


def test_a_request_that_overflows_the_minute_waits_until_60_seconds_have_passed():
    clock = Clock()
    b = budget(clock)
    b.acquire(80)
    b.acquire(30)
    assert len(clock.slept) == 1
    assert 60 < clock.slept[0] <= 61  # until the first 80 leave the last 60 seconds


def test_a_new_calendar_minute_does_not_reset_the_count():
    # What happened in production: 80 at :55, then 30 at :05 of the next minute. Those are two
    # calendar minutes but the same 60 seconds, and the weather service refused the second.
    clock = Clock(start=1_000_035.0)  # :55 of a minute
    b = budget(clock)
    b.acquire(80)
    clock.now += 10  # :05 of the next minute
    b.acquire(30)
    assert len(clock.slept) == 1
    assert 50 < clock.slept[0] <= 51  # until 60 s after the first request


def test_waits_only_until_enough_of_the_minute_has_freed_up():
    clock = Clock()
    b = budget(clock)
    b.acquire(50)
    clock.now += 30
    b.acquire(50)
    clock.now += 10
    b.acquire(30)  # the first 50 leave the window 20 s from now; that is enough
    assert len(clock.slept) == 1
    assert 20 < clock.slept[0] <= 21


def test_a_full_minute_reported_by_the_service_makes_the_next_request_wait():
    clock = Clock()
    b = budget(clock)
    b.acquire(10)
    b.fill_minute()
    b.acquire(10)
    assert len(clock.slept) == 1
    assert 60 < clock.slept[0] <= 61


def test_the_hourly_and_daily_allowances_are_refused_not_waited_for():
    clock = Clock()
    b = budget(clock, per_hour=150)
    b.acquire(100)
    clock.now += 60
    with pytest.raises(WeatherAllowanceUsedUp, match="hourly"):
        b.acquire(60)

    b = budget(Clock(), per_day=50, per_minute=100)
    with pytest.raises(WeatherAllowanceUsedUp, match="daily"):
        b.acquire(60)


def test_remaining_today_counts_down():
    b = budget(Clock())
    b.acquire(70)
    assert b.remaining_today() == 1_930


def test_oversized_requests_must_be_split():
    with pytest.raises(ValueError):
        budget(Clock()).acquire(101)


def test_gives_up_if_the_minute_never_frees_up_in_time():
    clock = Clock()
    b = WeatherBudget(
        per_minute=100, per_hour=1_000, per_day=2_000, max_wait_s=5, clock=clock, sleep=clock.sleep
    )
    b.acquire(100)
    with pytest.raises(WeatherBudgetExceeded, match="busy"):
        b.acquire(10)


def test_waiting_for_the_next_minute_does_not_block_other_requests():
    clock = Clock()
    b = budget(clock)
    locked_while_sleeping = []

    def sleep(seconds):
        locked_while_sleeping.append(b._lock.locked())
        clock.sleep(seconds)

    b._sleep = sleep
    b.acquire(80)
    b.acquire(30)

    assert locked_while_sleeping == [False]


def test_a_busy_minute_is_not_reported_as_a_used_up_allowance():
    clock = Clock()
    b = WeatherBudget(
        per_minute=100, per_hour=1_000, per_day=2_000, max_wait_s=5, clock=clock, sleep=clock.sleep
    )
    b.acquire(100)
    with pytest.raises(WeatherBudgetExceeded) as raised:
        b.acquire(10)
    assert not isinstance(raised.value, WeatherAllowanceUsedUp)
