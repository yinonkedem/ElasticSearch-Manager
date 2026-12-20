"""Since when an index had no search (no write): two scans' counters compared."""

from datetime import UTC, datetime, timedelta

from esm.ingest.indices import quiet_since

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
BEFORE = NOW - timedelta(hours=5)


def test_a_counter_that_grew_starts_the_quiet_time_now() -> None:
    assert quiet_since(12, 10, NOW - timedelta(days=9), BEFORE.timestamp(), NOW) == NOW


def test_a_counter_that_stayed_keeps_its_time_or_starts_at_the_scan_before() -> None:
    since = NOW - timedelta(days=9)
    assert quiet_since(10, 10, since, BEFORE.timestamp(), NOW) == since
    # Known counters but no time yet (the scans before this release): quiet since the scan before.
    assert quiet_since(10, 10, None, BEFORE.timestamp(), NOW) == BEFORE


def test_what_the_scans_cannot_tell_is_never_counted_as_quiet() -> None:
    # Counted down: a node restarted or a shard moved, searches in between are unknown.
    assert quiet_since(3, 10, NOW - timedelta(days=9), BEFORE.timestamp(), NOW) == NOW
    # The first scan of an index.
    assert quiet_since(0, None, None, None, NOW) == NOW
    # Closed: no counter; what was known stays.
    since = NOW - timedelta(days=9)
    assert quiet_since(None, 10, since, BEFORE.timestamp(), NOW) == since
