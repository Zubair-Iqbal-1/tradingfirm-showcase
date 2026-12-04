"""The limits' numbers at, below and above their values (S3; spec §6)."""

import limits
from tests.conftest import ManualClock


def test_numbers_are_the_specs():
    assert (limits.LINK_PER_MINUTE, limits.LINK_BURST, limits.WRITES_PER_HOUR, limits.STRANGERS_PER_MINUTE) == \
        (120, 40, 20, 300)


def test_link_burst_at_below_and_above():
    lim = limits.Limits(clock=ManualClock())
    assert all(lim.link_ok(1) for _ in range(limits.LINK_BURST))         # 40 at once pass
    assert not lim.link_ok(1)                                             # the 41st does not


def test_link_refill_is_two_a_second():
    clock = ManualClock()
    lim = limits.Limits(clock=clock)
    for _ in range(limits.LINK_BURST):
        lim.link_ok(1)
    clock.t += 0.49
    assert not lim.link_ok(1)                                             # 0.98 of a token
    clock.t += 0.02
    assert lim.link_ok(1)                                                 # 1.0


def test_writes_20_an_hour():
    clock = ManualClock()
    lim = limits.Limits(clock=clock)
    assert all(lim.write_ok(5) for _ in range(20)) and not lim.write_ok(5)
    clock.t += 179.0
    assert not lim.write_ok(5)
    clock.t += 1.0
    assert lim.write_ok(5)


def test_strangers_counted_at_below_and_above_300():
    clock = ManualClock(t=60.0)
    lim = limits.Limits(clock=clock)
    assert all(lim.stranger() for _ in range(299))
    assert lim.stranger() is True                                         # the 300th is still logged
    assert lim.stranger() is False and lim.refused_unlogged == 1          # the 301st is counted, not logged
    clock.t += 60.0
    assert lim.stranger() is True and lim.refused_this_minute == 1        # a new minute


def test_an_idle_link_never_builds_more_than_its_burst():
    """Reviewer V5: ten idle minutes refill to 40, never to 1,200."""
    clock = ManualClock()
    lim = limits.Limits(clock=clock)
    lim.link_ok(1)
    clock.t += 600.0
    assert all(lim.link_ok(1) for _ in range(limits.LINK_BURST))
    assert not lim.link_ok(1)


def test_the_minute_rolls_over_once_with_its_counts():
    clock = ManualClock(t=60.0)
    lim = limits.Limits(clock=clock)
    for _ in range(310):
        lim.stranger()
    assert lim.rollover() is None                                  # the minute has not ended
    clock.t = 120.0
    lim.stranger()
    assert lim.last_minute == (310, 10) and lim.rollover() == (310, 10) and lim.rollover() is None
    clock.t = 180.0
    lim.stranger()
    assert lim.last_minute == (1, 0) and lim.rollover() is None    # nothing unlogged: no count line


def test_links_have_their_own_buckets():
    lim = limits.Limits(clock=ManualClock())
    for _ in range(limits.LINK_BURST):
        lim.link_ok(1)
    assert not lim.link_ok(1) and lim.link_ok(2)
