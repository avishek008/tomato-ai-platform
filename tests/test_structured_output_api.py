from uuid import UUID

import httpx
import pytest
from sqlalchemy import text

from backend.gateway.providers.mock_provider import MockProvider
from backend.gateway.budgets.execution import RequestBudget
from backend.gateway.budgets.exceptions import BudgetError, InsufficientTokenBudgetError

pytestmark = pytest.mark.anyio
URL = "/v1/chat/completions"


def body(content='{"amount":12}'):
    return {"model":"auto","messages":[{"role":"user","content":content}],
            "response_format":{"type":"json_schema","json_schema":{
                "name":"refund","strict":True,"schema":{
                    "type":"object","properties":{"amount":{"type":"integer","minimum":0}},
                    "required":["amount"],"additionalProperties":False}}}}


async def rows(conn, r):
    return (await conn.execute(text("""
        SELECT attempt_number,status,total_tokens,provider FROM budget_reservations
        WHERE request_id=:rid ORDER BY attempt_number
    """), {"rid":UUID(r.headers["x-tomato-request-id"])})).mappings().all()


async def test_valid_json(authenticated_client, db_connection):
    r = await authenticated_client.post(URL,json=body())
    assert r.status_code == 200
    assert r.json()["choices"][0]["message"]["content"] == '{"amount":12}'
    records = await rows(db_connection,r)
    assert len(records)==1 and records[0]["status"]=="settled"


@pytest.mark.parametrize("mode", ["bad_schema","stream","tools","remote_ref"])
async def test_invalid_contract_before_reservation(authenticated_client, monkeypatch, mode):
    data = body()
    schema = data["response_format"]["json_schema"]["schema"]
    if mode == "bad_schema":
        schema["required"] = "x"
    elif mode == "stream":
        data["stream"] = True
    elif mode == "tools":
        data["tools"] = [{"type":"function","function":{"name":"lookup"}}]
    else:
        schema["$ref"] = "https://example.org"
    monkeypatch.setattr(RequestBudget,"reserve",lambda *a,**k: pytest.fail("reserved"))
    r = await authenticated_client.post(URL,json=data)
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "invalid_response_format"


@pytest.mark.parametrize("outcome", ["valid","invalid","timeout","budget","settlement"])
async def test_controlled_repair(authenticated_client, db_connection, monkeypatch, outcome):
    original = MockProvider.chat_completion
    settle = RequestBudget.settle
    reserve = RequestBudget.reserve
    attempts = []
    settlements = []

    async def run(self, request):
        attempts.append(request)
        if len(attempts)==2 and outcome=="timeout":
            raise httpx.ReadTimeout("simulated")
        response = await original(self,request)
        if len(attempts)==2 and outcome=="valid":
            response.choices[0].message.content = '{"amount":12}'
        return response

    async def charge(self, *args, **kwargs):
        settlements.append(1)
        if outcome=="settlement" and len(settlements)==2:
            raise BudgetError()
        return await settle(self,*args,**kwargs)

    async def hold(self, *args, **kwargs):
        if outcome=="budget" and self.attempt_number:
            raise InsufficientTokenBudgetError()
        return await reserve(self,*args,**kwargs)

    monkeypatch.setattr(MockProvider,"chat_completion",run)
    monkeypatch.setattr(RequestBudget,"settle",charge)
    monkeypatch.setattr(RequestBudget,"reserve",hold)
    r = await authenticated_client.post(URL,json=body('{"amount":"wrong"}'))
    assert len(attempts) == (1 if outcome=="budget" else 2)
    assert r.status_code == {"valid":200,"invalid":502,"timeout":502,
                             "budget":429,"settlement":503}[outcome]
    records = await rows(db_connection,r)
    assert [x["attempt_number"] for x in records] == list(range(1,len(attempts)+1))
    assert len({x["provider"] for x in records})==1
    assert records[0]["status"]=="settled"
    if outcome in ("invalid","valid"):
        assert records[1]["status"]=="settled"
    if outcome=="timeout":
        assert records[1]["status"]=="pending_reconciliation"
    if outcome=="valid":
        assert sum(x["total_tokens"] for x in records)==r.json()["usage"]["total_tokens"]
    if outcome=="invalid":
        assert "wrong" not in r.text
        assert r.json()["detail"]["code"]=="invalid_structured_output"
