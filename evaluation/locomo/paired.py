"""Paired accuracy differences with percentile intervals over resampled conversations."""
from collections import defaultdict
from itertools import combinations
from random import Random


def contrasts(rows):
    comparisons = []
    for first, second in combinations(range(3), 2):
        counts = defaultdict(lambda: [0, 0, 0])
        for row in rows:
            block = counts[row["id"].split("_q")[0]]
            a, b = (row["predictions"][i] == row["gold"] for i in (first, second))
            block[0] += 1
            block[1] += a and not b
            block[2] += b and not a
        blocks = list(counts.values())
        total, first_wins, second_wins = map(sum, zip(*blocks))
        rng = Random(42)
        differences = []
        for _ in range(10000):
            sample = rng.choices(blocks, k=len(blocks))
            n, x, y = map(sum, zip(*sample))
            differences.append(100 * (y - x) / n)
        differences.sort()
        comparisons.append(dict(first=first, second=second, firstOnly=first_wins,
                                secondOnly=second_wins, difference=100*(second_wins-first_wins)/total,
                                interval=[differences[249], differences[9749]]))
    return comparisons
