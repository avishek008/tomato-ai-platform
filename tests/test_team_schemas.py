from decimal import Decimal

import pytest

from pydantic import ValidationError

from backend.control_plane.schemas import (
    EvalTeamRequest,
    EvalTeamResponse,
)


def test_default_team_configuration():
    team = EvalTeamRequest()

    assert team.rpm == 60
    assert team.budget_inr == Decimal("1000.00")
    assert team.blocked_topics == []


def test_custom_team_configuration():
    team = EvalTeamRequest(
        rpm=100,
        budget_inr=Decimal("500"),
        blocked_topics=["gambling"],
    )

    assert team.rpm == 100
    assert team.budget_inr == Decimal("500")
    assert team.blocked_topics == ["gambling"]


def test_negative_budget_rejected():
    with pytest.raises(ValidationError):
        EvalTeamRequest(budget_inr=-100)


def test_negative_rpm_rejected():
    with pytest.raises(ValidationError):
        EvalTeamRequest(rpm=-1)


def test_zero_budget_allowed():
    team = EvalTeamRequest(budget_inr=0)

    assert team.budget_inr == 0


def test_team_response_contract():
    response = EvalTeamResponse(
        api_key="tm_example_only"
    )

    assert response.model_dump() == {
        "api_key": "tm_example_only"
    }