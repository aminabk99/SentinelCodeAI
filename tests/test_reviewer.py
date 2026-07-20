from reviewer import parse_json, normalize_review, render_markdown


def test_parse_json_clean_and_fenced():
    assert parse_json('{"summary":"ok","findings":[]}')["summary"] == "ok"
    assert parse_json('```json\n{"summary":"x","findings":[]}\n```')["summary"] == "x"


def test_normalize_coerces_bad_fields():
    r = normalize_review({"summary": "s", "findings": [
        {"file": "a.py", "line": "not-a-number", "severity": "SPICY", "category": "???", "title": "t"},
    ]})
    f = r["findings"][0]
    assert f["line"] is None and f["severity"] == "low" and f["category"] == "suggestion"


def test_render_markdown_empty_and_findings():
    assert "No issues found" in render_markdown({"summary": "clean", "findings": []})
    md = render_markdown({"summary": "s", "findings": [
        {"file": "a.py", "line": 5, "severity": "critical", "category": "security",
         "title": "sqli", "detail": "d", "suggestion": "fix it"},
    ]})
    assert "sqli" in md and "critical" in md and "Fix:" in md
