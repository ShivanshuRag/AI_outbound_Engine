from engine.scoring import score_company
from engine.classifier import classify_reply


def test_top_fit_company_scores_high():
    score, tier, reasons = score_company({
        "company_name": "Demo SaaS",
        "domain": "demo.example",
        "industry": "B2B SaaS",
        "employee_count": 120,
        "country": "United States",
        "funding_stage": "Series A",
        "hiring_signal": 1,
    })
    assert score == 100
    assert tier == "A"
    assert len(reasons) >= 5


def test_missing_data_does_not_receive_assumed_fit_points():
    score, tier, _ = score_company({"company_name": "Unknown Co", "domain": "unknown.example"})
    assert score == 5
    assert tier == "D"


def test_unsubscribe_is_classified():
    result = classify_reply("Please unsubscribe me and do not email again.")
    assert result["intent"] == "unsubscribe"
    assert result["sentiment"] == "negative"


def test_meeting_request_is_classified():
    result = classify_reply("Sounds good. Let's schedule 15 minutes next week.")
    assert result["intent"] == "meeting_request"
    assert result["sentiment"] == "positive"


def test_gemini_json_uses_gemini_key_and_parses_json(monkeypatch):
    import os
    from engine import research

    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "candidates": [{
                    "content": {"parts": [{"text": '{"result":"ok"}'}]}
                }]
            }

    def fake_post(url, headers, json, timeout):
        captured.update(url=url, headers=headers, payload=json, timeout=timeout)
        return FakeResponse()

    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    monkeypatch.setattr(research.requests, "post", fake_post)

    result = research._gemini_json("Return a JSON object")

    assert result == {"result": "ok"}
    assert captured["url"].endswith("/models/gemini-test-model:generateContent")
    assert captured["headers"]["x-goog-api-key"] == "test-gemini-key"
    assert captured["payload"]["generationConfig"]["responseMimeType"] == "application/json"
