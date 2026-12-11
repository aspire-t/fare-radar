from fare_radar.cli import compute_sleep


class FixedRng:
    def __init__(self, value):
        self.value = value

    def uniform(self, a, b):
        return self.value


def test_jitter_within_bounds():
    assert compute_sleep(3600, 0.2, 0, FixedRng(0.2)) == 3600 * 1.2
    assert compute_sleep(3600, 0.2, 0, FixedRng(-0.2)) == 3600 * 0.8


def test_pause_added_as_increment():
    assert compute_sleep(3600, 0.2, 7200, FixedRng(0)) == 3600 + 7200


def test_floor_of_60_seconds():
    assert compute_sleep(60, 0.2, 0, FixedRng(-0.2)) == 60
