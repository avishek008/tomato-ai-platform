"""Offline demonstration only. Scripted answers do not measure real model quality."""
import asyncio
from uuid import uuid4

from backend.evaluations.runner import Case, Plan, Reply, Revision, run, summarize


async def simulated(call):
    if call.model == "demo-b" and call.case_key == "late":
        raise TimeoutError()
    answer = "refund" if call.case_key == "refund" or call.version == 1 else "delivery"
    return Reply(call.model, answer, uuid4())


async def main():
    team, prompt = uuid4(), uuid4()
    plan = Plan(versions=[1, 2], models=["demo-a", "demo-b"], cases=[
        Case(key="refund", values={"question": "Return my money"}, expected="refund"),
        Case(key="late", values={"question": "Where is my order?"}, expected="delivery"),
    ])
    revisions = [Revision(team, prompt, 1, "Classify the request.", "{{question}}"),
                 Revision(team, prompt, 2, "Choose refund or delivery.", "{{question}}")]
    rows = await run(plan, team_id=team, prompt_id=prompt, revisions=revisions, invoke=simulated)
    print("Offline simulation with scripted responses")
    for g in summarize(rows):
        print("V{version} {model}  accuracy={accuracy:.0%}  mismatches={mismatches}  errors={errors}".format(**g))


if __name__ == "__main__":
    asyncio.run(main())
