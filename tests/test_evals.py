"""Test the evaluation code and its labelled data, without a model."""

from evals import judge, run


def test_labelled_calls_are_complete_and_unique():
    """Check the data in calls.jsonl."""
    cases = run.load_cases()
    assert len({c["id"] for c in cases}) == len(cases)
    assert 0 < sum(c["should_send"] for c in cases) < len(cases)
    for case in cases:
        assert run.to_call(case).title and case["why"] and case["today"]


def test_majority_and_interval():
    """Check the majority vote and the Wilson interval."""
    assert run.majority([[True, False], [True, True], [False, False]]) == [True, False]
    assert run.interval(8, 10) == "80% (49% to 94%)"
    assert run.interval(0, 0) == "n/a"


def test_report_counts_misses_and_false_alarms():
    """Check the precision and the listed mistakes."""
    cases = [
        {"title": "A", "why": "w", "should_send": True},
        {"title": "B", "why": "w", "should_send": True},
        {"title": "C", "why": "w", "should_send": False},
    ]
    text = run.report([run.Result("m", [[True, False, True]])], cases)
    assert "| m | 50%" in text
    assert "missed: B" in text and "sent, but should not be: C" in text


def graded(call_id, grounded, useful):
    """Build a graded reason for a test."""
    grade = judge.Grade(explanation="because", grounded=grounded, useful=useful)
    return judge.Graded(call_id, "motivo", grade)


def test_judge_checks_use_real_calls_and_cover_both_failures():
    """Check the data in judge_checks.jsonl."""
    checks = judge.load_checks()
    assert {c["id"] for c in checks} <= {c["id"] for c in run.load_cases()}
    for name in ("grounded", "useful"):
        assert {c[name] for c in checks} == {True, False}


def test_judge_report_scores_the_judge_and_lists_failures():
    """Check the report of the written reasons."""
    checks = [{"grounded": True, "useful": True}, {"grounded": False, "useful": True}]
    answers = [graded("a", True, True), judge.Graded("b", "x", None)]
    items = [graded("a", True, True), graded("b", False, True), judge.Graded("c", "x", None)]
    text = judge.report(checks, answers, {"m": items}, run.interval)
    assert "grounded: 1 of 2" in text  # no reply counts against the judge
    assert "| m | 50%" in text and text.count("- m, ") == 1
    assert "| 1 |" in text


def test_agreement_discounts_luck():
    """Check the share of equal grades and kappa."""
    assert judge.agreement([(True, True), (False, False)]) == (1.0, 1.0)
    assert judge.agreement([(True, True), (True, True)]) == (1.0, None)
    same, kappa = judge.agreement([(True, True), (True, False), (False, True), (False, False)])
    assert (same, kappa) == (0.5, 0.0)


def test_sheet_round_trip(tmp_path):
    """Check that a saved sheet can be graded and compared."""
    path = tmp_path / "sheet.csv"
    cases = run.load_cases()
    run.save_for_people(path, {"m": [graded(cases[0]["id"], True, False)]}, cases)
    assert "no graded rows" in judge.compare_with_person(path)
    header, row = path.read_text(encoding="utf-8").rsplit(",,,yes,no", 1)[0], ",yes,yes,yes,no\n"
    path.write_text(header + row, encoding="utf-8")
    assert judge.compare_with_person(path).splitlines() == [
        "grounded: 1 rows, 100% agreement, kappa n/a (every grade is the same)",
        "useful: 1 rows, 0% agreement, kappa 0.00",
    ]
