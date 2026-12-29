from evals import run


def test_labelled_calls_are_complete_and_unique():
    cases = run.load_cases()
    assert len({c["id"] for c in cases}) == len(cases)
    assert 0 < sum(c["should_send"] for c in cases) < len(cases)
    for case in cases:
        assert run.to_call(case).title and case["why"] and case["today"]


def test_majority_and_interval():
    assert run.majority([[True, False], [True, True], [False, False]]) == [True, False]
    assert run.interval(8, 10) == "80% (49% to 94%)"
    assert run.interval(0, 0) == "n/a"


def test_report_counts_misses_and_false_alarms():
    cases = [
        {"title": "A", "why": "w", "should_send": True},
        {"title": "B", "why": "w", "should_send": True},
        {"title": "C", "why": "w", "should_send": False},
    ]
    text = run.report([run.Result("m", [[True, False, True]])], cases)
    assert "| m | 50%" in text
    assert "missed: B" in text and "sent, but should not be: C" in text
