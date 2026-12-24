from github_client import check_conclusion


def test_gate_maps_severity_to_conclusion():
    assert check_conclusion([{"severity": "critical"}])[0] == "failure"
    assert check_conclusion([{"severity": "high"}])[0] == "neutral"
    assert check_conclusion([{"severity": "high"}], fail_on="high")[0] == "failure"
    assert check_conclusion([{"severity": "medium"}])[0] == "neutral"
    assert check_conclusion([{"severity": "low"}])[0] == "success"
    assert check_conclusion([])[0] == "success"
