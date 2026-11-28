from datetime import datetime
import pytest
from mem import timeutil as t

ANCHOR = t.parse_ts("2026-11-03T19:50:00+05:30")   # Tuesday

def test_offset_is_read_from_timestamp():
    assert t.offset_min(t.parse_ts("2026-11-03T19:50:00+05:30")) == 330

def test_z_suffix_is_utc():
    assert t.offset_min(t.parse_ts("2026-11-03T14:20:00Z")) == 0

def test_naive_timestamp_raises_time_parse_error():
    with pytest.raises(t.TimeParseError):
        t.parse_ts("2026-11-03T19:50:00")

def test_from_next_week_is_monday_midnight():
    assert t.to_iso(t.resolve_phrase("from next week", ANCHOR)) == "2026-11-09T00:00:00+05:30"

def test_this_thursday_from_tuesday():
    assert t.resolve_phrase("this Thursday", ANCHOR).date().isoformat() == "2026-11-05"

def test_the_sixth_is_the_next_sixth():
    assert t.resolve_phrase("the 6th", ANCHOR).date().isoformat() == "2026-11-06"

def test_unknown_phrase_returns_none():
    assert t.resolve_phrase("sometime soonish", ANCHOR) is None

def test_day_table_has_fourteen_lines_with_weekdays():
    lines = t.day_table(ANCHOR).splitlines()
    assert len(lines) == 14 and lines[0] == "2026-11-03 Tue"

def test_next_local_morning_after_2230_is_next_day_0700():
    now = t.parse_ts("2026-11-10T22:30:00+05:30")
    assert t.to_iso(t.next_local(now, 7, 0)) == "2026-11-11T07:00:00+05:30"

def test_today_tomorrow_next_weekday():
    assert t.resolve_phrase("Tomorrow", ANCHOR).date().isoformat() == "2026-11-04"
    assert t.resolve_phrase("tonight", ANCHOR).date().isoformat() == "2026-11-03"
    assert t.resolve_phrase("next Thursday", ANCHOR).date().isoformat() == "2026-11-12"

def test_this_weekday_today_before_noon_counts():
    morning = t.parse_ts("2026-11-03T09:00:00+05:30")
    assert t.resolve_phrase("this Tuesday", morning).date().isoformat() == "2026-11-03"
    assert t.resolve_phrase("this Tuesday", ANCHOR).date().isoformat() == "2026-11-10"

def test_nth_rolls_to_next_month():
    assert t.resolve_phrase("2nd", ANCHOR).date().isoformat() == "2026-12-02"


def test_next_week_is_monday_midnight():
    assert t.to_iso(t.resolve_phrase("next week", ANCHOR)) == "2026-11-09T00:00:00+05:30"
