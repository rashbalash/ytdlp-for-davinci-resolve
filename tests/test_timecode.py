import pytest

from rf_engine.timecode import format_time, parse_time, timecode_to_frame, validate_range


def test_parse_time_forms():
    assert parse_time("90") == 90
    assert parse_time("1:30") == 90
    assert parse_time("01:02:03") == 3723
    assert parse_time("1:30.5") == 90.5
    assert parse_time(" 100:00 ") == 6000


@pytest.mark.parametrize("bad", ["", "abc", "1:75", "-5", "1:2:3:4", "1.5:30", "1:", "nan"])
def test_parse_time_rejects(bad):
    with pytest.raises(ValueError):
        parse_time(bad)


def test_format_time():
    assert format_time(0) == "00:00:00"
    assert format_time(3723.9) == "01:02:03"
    assert format_time(100) == "00:01:40"


def test_validate_range():
    assert validate_range(10, 5, 100) == "Out must be after In."
    assert validate_range(10, 10, 100) == "Out must be after In."
    assert validate_range(10, 200, 100) == "Out is past the end of the video (00:01:40)."
    assert validate_range(10, 20, 100) is None
    assert validate_range(10, 200, None) is None
    assert validate_range(-1, 5, 100) == "In must be 0 or later."


def test_timecode_to_frame_ndf():
    assert timecode_to_frame("01:00:00:00", 24, False) == 86400
    assert timecode_to_frame("00:00:01;05", 23.976, False) == 29


def test_timecode_to_frame_df():
    assert timecode_to_frame("00:01:00;02", 29.97, True) == 1800
    assert timecode_to_frame("00:10:00;00", 29.97, True) == 17982
    assert timecode_to_frame("00:01:00;04", 59.94, True) == 3600
    # drop_frame ignored for non-30/60 rates
    assert timecode_to_frame("00:01:00:00", 25, True) == 1500


def test_timecode_to_frame_rejects_garbage():
    with pytest.raises(ValueError):
        timecode_to_frame("1:00", 24, False)


def test_parse_time_rejects_non_ascii_digits():
    with pytest.raises(ValueError):
        parse_time("١٢")
