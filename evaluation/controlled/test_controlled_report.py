"""Software unit tests for evaluation/controlled/report.py.

All numeric fixtures here are fabricated software-test data and are
strictly excluded from any human-study results.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import report as cr


def test_linear_weighted_kappa_known_values():
    # Perfect agreement
    assert cr.linear_weighted_kappa([1, 2, 3, 2], [1, 2, 3, 2]) == 1.0
    # Zero expected disagreement -> undefined (None)
    assert cr.linear_weighted_kappa([3, 3, 3], [3, 3, 3]) is None
    # Partial agreement
    k = cr.linear_weighted_kappa([1, 2, 3, 3], [1, 3, 2, 3])
    assert k is not None and 0.0 < k < 1.0


def test_load_ratings_requires_note_for_score_1(tmp_path: Path):
    key = {"R1-001": ("c1", "current", "none")}
    original = {"R1-001": {"history": "h", "request": "req", "reply": "rep"}}

    bad_csv = tmp_path / "bad.csv"
    with bad_csv.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["code", "history", "request", "reply", *cr.DIMENSIONS, "notes"])
        w.writeheader()
        w.writerow({"code": "R1-001", "history": "h", "request": "req", "reply": "rep",
                    "factual_consistency": 1, "relevance": 3, "initiative": 3, "professional_tone": 3, "notes": ""})
    with pytest.raises(ValueError, match="requires a short note"):
        cr.load_ratings(bad_csv, key, original)

    good_csv = tmp_path / "good.csv"
    with good_csv.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["code", "history", "request", "reply", *cr.DIMENSIONS, "notes"])
        w.writeheader()
        w.writerow({"code": "R1-001", "history": "h", "request": "req", "reply": "rep",
                    "factual_consistency": 1, "relevance": 3, "initiative": 3, "professional_tone": 3,
                    "notes": "Contradicts updated fact"})
    loaded = cr.load_ratings(good_csv, key, original)
    assert loaded[("c1", "current", "none")] == [1, 3, 3, 3]


def test_publish_private_output_with_synthetic_ratings(tmp_path: Path):
    # Read existing frozen templates without modifying them, fill synthetic ratings in tmp_path
    r1_orig = list(csv.DictReader((HERE / "reviewer-1.csv").open()))
    r2_orig = list(csv.DictReader((HERE / "reviewer-2.csv").open()))
    r1_syn = tmp_path / "syn_r1.csv"
    r2_syn = tmp_path / "syn_r2.csv"
    for src, dst in [(r1_orig, r1_syn), (r2_orig, r2_syn)]:
        with dst.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(src[0].keys()))
            w.writeheader()
            for row in src:
                row = dict(row)
                for d in cr.DIMENSIONS:
                    row[d] = "3"
                w.writerow(row)
    priv_out = tmp_path / "private_summary.json"
    cr.publish([r1_syn, r2_syn], private_output=priv_out)
    data = json.loads(priv_out.read_text())
    assert data["human"]["matched_n"] == 72
    assert data["human"]["exact_agreement"]["factual_consistency"] == 1.0
    # Zero expected disagreement -> None
    assert data["human"]["linear_weighted_kappa"]["factual_consistency"] is None
