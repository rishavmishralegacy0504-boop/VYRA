"""Automated unit, API, and security regression tests for VYRA."""

from fastapi.testclient import TestClient

from app.main import app
from app.nlp_engine import analyze_transcript, normalize_spoken_numbers

client = TestClient(app)


def test_spoken_indian_numbers():
    assert "150" in normalize_spoken_numbers("Ramesh ka dedh sau udhaar likho")
    assert "500" in normalize_spoken_numbers("paanch sau rupay cash sale")


def test_multi_intent_hinglish_parsing():
    phrase = (
        "Ramesh bhaiya ka ₹180 udhaar likho - 2 kilo aata aur ek chai patti. "
        "Tata Namak ke 20 packet kal ke liye order mein add kar do."
    )
    actions = analyze_transcript(phrase)
    assert len(actions) == 2
    assert actions[0].intent == "udhaar"
    assert actions[0].amount_inr == 180
    assert actions[1].intent == "restock"
    assert actions[1].restock_qty == 20


def test_api_startup_without_env_and_ambiguity_flow():
    res_reset = client.post("/api/reset")
    assert res_reset.status_code == 200

    res_health = client.get("/health")
    assert res_health.status_code == 200

    res_ambig = client.post(
        "/api/voice",
        json={"transcript": "Ramesh ka dedh sau udhaar likho", "discreet_mode": False},
    )
    data = res_ambig.json()
    assert data["status"] == "needs_clarification"
    assert len(data["clarification"]["candidates"]) == 2

    res_discreet = client.post(
        "/api/voice",
        json={"transcript": "Sunita ji ka 200 udhaar likho", "discreet_mode": True},
    )
    d2 = res_discreet.json()
    assert d2["status"] == "ok"
    assert "200" not in d2["spoken_reply"]
    assert "Sunita" not in d2["spoken_reply"]

    res_undo = client.post(f"/api/undo/{d2['batch_id']}")
    assert res_undo.status_code == 200


def test_clarify_rejects_invalid_customer_and_nonpositive_amounts():
    client.post("/api/reset")
    before = client.get("/api/state").json()["summary"]

    res_bad_cust = client.post(
        "/api/clarify",
        json={"intent": "udhaar", "customer_id": "nonexistent_id", "amount_inr": 100},
    )
    assert res_bad_cust.status_code == 404

    res_zero = client.post(
        "/api/clarify",
        json={"intent": "udhaar", "customer_id": "cust_sunita", "amount_inr": 0},
    )
    assert res_zero.status_code == 422

    res_neg = client.post(
        "/api/clarify",
        json={"intent": "udhaar", "customer_id": "cust_sunita", "amount_inr": -500},
    )
    assert res_neg.status_code == 422

    after = client.get("/api/state").json()["summary"]
    assert before == after
