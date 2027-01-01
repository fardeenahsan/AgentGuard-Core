from scripts.benchmark import percentile


def test_nearest_rank_percentiles():
    values = [10, 20, 30, 40]
    assert percentile(values, 50) == 20
    assert percentile(values, 95) == 40
    assert percentile(values, 99) == 40


def test_percentile_handles_empty_input():
    assert percentile([], 95) == 0.0
