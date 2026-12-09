from __future__ import annotations

import random
from datetime import datetime

import pytest

from krd.models import KRDError
from krd.timeutils import next_daily, parse_clock, sample_window, subtract_window, to_utc, window_utc


def test_cross_midnight_window():
    start, end = window_utc("2026-11-15", "23:30", "07:00", "Asia/Shanghai")
    assert end - start == 7.5 * 3600
    assert datetime.fromtimestamp(start, __import__('zoneinfo').ZoneInfo("Asia/Shanghai")).day == 15
    assert datetime.fromtimestamp(end, __import__('zoneinfo').ZoneInfo("Asia/Shanghai")).day == 16


def test_nonexistent_dst_time_rejected():
    with pytest.raises(KRDError) as error:
        to_utc("2026-03-08", "02:30", "America/New_York")
    assert error.value.code == "nonexistent_local_time"


def test_next_daily_is_future():
    now = to_utc("2026-11-15", "23:01", "Asia/Shanghai")
    due = next_daily(now, "23:00", "Asia/Shanghai")
    assert datetime.fromtimestamp(due, __import__('zoneinfo').ZoneInfo("Asia/Shanghai")).day == 16


def test_random_sequence_respects_capacity_and_intervals():
    schedule = {"start": "09:00", "end": "10:00", "occurrences": 4, "window_mode": "interval_random", "interval_minutes": [5, 10]}
    points = sample_window(schedule, "2026-11-16", "Asia/Shanghai", random.Random(7))
    assert len(points) == 4
    assert all(5 * 60 <= b - a <= 10 * 60 for a, b in zip(points, points[1:]))


def test_impossible_random_sequence_rejected():
    schedule = {"start": "09:00", "end": "09:10", "occurrences": 4, "window_mode": "interval_random", "interval_minutes": [5, 10]}
    with pytest.raises(KRDError) as error:
        sample_window(schedule, "2026-11-16", "Asia/Shanghai", random.Random(1))
    assert error.value.code == "window_capacity"


def test_multi_occurrence_with_single_random_preserves_count():
    schedule = {"start": "09:00", "end": "10:00", "occurrences": 3}
    points = sample_window(schedule, "2026-11-16", "Asia/Shanghai", random.Random(1))
    assert len(points) == 3
    assert points == sorted(points)


def test_unknown_window_mode_rejected():
    schedule = {"start": "09:00", "end": "10:00", "window_mode": "sometimes"}
    with pytest.raises(KRDError) as error:
        sample_window(schedule, "2026-11-16", "Asia/Shanghai", random.Random(1))
    assert error.value.code == "invalid_window_mode"


def test_non_numeric_occurrences_rejected():
    schedule = {"start": "09:00", "end": "10:00", "occurrences": "x",
                "window_mode": "interval_random"}
    with pytest.raises(KRDError) as error:
        sample_window(schedule, "2026-11-16", "Asia/Shanghai", random.Random(1))
    assert error.value.code == "invalid_occurrences"


def test_blocked_interval_subtraction():
    segments = subtract_window(0, 100, [(10, 20), (50, 60)])
    assert segments == [(0, 10), (20, 50), (60, 100)]


def test_exact_and_window_seconds_are_preserved():
    assert parse_clock("09:00:37") == (9, 0, 37)
    exact = to_utc("2026-11-15", "09:00:37", "Asia/Shanghai")
    assert datetime.fromtimestamp(exact, __import__('zoneinfo').ZoneInfo("Asia/Shanghai")).second == 37
    start, end = window_utc("2026-11-15", "09:00:10", "09:00:50", "Asia/Shanghai")
    assert end - start == 40


def test_interval_seconds_are_supported():
    schedule = {"start": "09:00:00", "end": "09:01:00", "occurrences": 3,
                "window_mode": "interval_random", "interval_seconds": [10, 20]}
    points = sample_window(schedule, "2026-11-16", "Asia/Shanghai", random.Random(7))
    assert len(points) == 3
    assert all(10 <= b - a <= 20 for a, b in zip(points, points[1:]))


def test_next_daily_preserves_seconds():
    now = to_utc("2026-11-15", "23:00:00", "Asia/Shanghai")
    due = next_daily(now, "23:00:37", "Asia/Shanghai")
    local = datetime.fromtimestamp(due, __import__('zoneinfo').ZoneInfo("Asia/Shanghai"))
    assert (local.day, local.second) == (15, 37)
