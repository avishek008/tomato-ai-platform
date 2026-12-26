import json
import pytest
from backend.gateway.guardrails.redactor import redact_text, redact_request

@pytest.mark.parametrize("value,kind", [
    ("९८७६५४३२१०", "PHONE"),
    ("+९१ ९८७६५ ४३२१०", "PHONE"),
    ("०९८७६५४३२१०", "PHONE"),
    ("+91 98७६५-४३210", "PHONE"),
    ("9876543210", "PHONE"),
    ("२३४५ ६७८९ १२३४", "AADHAAR"),
    ("२३४५६७८९१२३४", "AADHAAR"),
    ("ABCDE१२३४F", "PAN"),
    ("demo@example.com", "EMAIL"),
])
def test_hindi_mask(value, kind):
    assert redact_text(f"विवरण {value} है।") == f"विवरण [REDACTED_{kind}] है।"

def test_other_numbers_unchanged():
    text = "ऑर्डर ORD-१००१ मूल्य ₹१,५०० और संदर्भ १२३४५६७८९०१२३४५"
    assert redact_text(text) == text

def test_json_string():
    data = {"phone":"९८७६५४३२१०", "order":"ORD-१००१"}
    from backend.gateway.schemas import ChatCompletionRequest
    req = ChatCompletionRequest(model="auto", messages=[
        {"role":"user", "content":json.dumps(data, ensure_ascii=True)}])
    result = redact_request(req)
    assert json.loads(result.request.messages[0].content) == {
        "phone":"[REDACTED_PHONE]", "order":"ORD-१००१"}
    assert result.total == 1
    assert json.loads(req.messages[0].content) == data

def test_hindi_request():
    from backend.gateway.schemas import ChatCompletionRequest
    req = ChatCompletionRequest(model="auto", messages=[
        {"role":"user", "content":"मेरा मोबाइल नंबर है ९८७६५४३२१०"}])
    result = redact_request(req)
    assert result.request.messages[0].content == "मेरा मोबाइल नंबर है [REDACTED_PHONE]"
    assert result.total == 1
