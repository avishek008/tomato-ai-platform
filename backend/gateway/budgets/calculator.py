from decimal import (
    Decimal,
    ROUND_CEILING,
    ROUND_HALF_UP,
    localcontext,
)

from backend.gateway.budgets.exceptions import (
    InvalidUsageError,
)

from backend.gateway.budgets.schemas import (
    ActualUsage,
    AvailableBudget,
    BudgetEstimate,
)

from backend.gateway.routing.engine import RoutingEngine

from backend.gateway.routing.metadata import (
    ProviderMetadata,
)

from backend.gateway.schemas import ChatCompletionRequest


MONEY_PRECISION = Decimal("0.000000000001")

MAX_MONEY = Decimal("1000000000000")

MAX_BIGINT = 9223372036854775807


class BudgetCalculator:
    """Calculate estimated and actual LLM resource consumption."""

    @staticmethod
    def _validate_tokens(
        value: int,
        field_name: str,
    ) -> None:

        if type(value) is not int:
            raise InvalidUsageError(
                f"{field_name} must be an integer"
            )

        if value < 0:
            raise InvalidUsageError(
                f"{field_name} cannot be negative"
            )

        if value > MAX_BIGINT:
            raise InvalidUsageError(
                f"{field_name} exceeds database capacity"
            )

    @staticmethod
    def _validate_money(
        value: Decimal,
        field_name: str,
    ) -> None:

        if not isinstance(value, Decimal):
            raise InvalidUsageError(
                f"{field_name} must be a Decimal"
            )

        if not value.is_finite():
            raise InvalidUsageError(
                f"{field_name} must be finite"
            )

        if value < 0:
            raise InvalidUsageError(
                f"{field_name} cannot be negative"
            )

        if value >= MAX_MONEY:
            raise InvalidUsageError(
                f"{field_name} exceeds database capacity"
            )

    @staticmethod
    def estimate_mock_input_tokens(
        request: ChatCompletionRequest,
    ) -> int:
        """Estimate input tokens for our text-only mock providers."""

        return sum(
            len(message.content.split())
            for message in request.messages
        )

    @classmethod
    def calculate_cost(
        cls,
        provider: ProviderMetadata,
        input_tokens: int,
        output_tokens: int,
        *,
        reservation: bool = False,
    ) -> Decimal:

        cls._validate_tokens(
            input_tokens,
            "input_tokens",
        )

        cls._validate_tokens(
            output_tokens,
            "output_tokens",
        )

        cls._validate_money(
            provider.input_cost_per_million,
            "input_cost_per_million",
        )

        cls._validate_money(
            provider.output_cost_per_million,
            "output_cost_per_million",
        )

        with localcontext() as context:

            context.prec = 50

            cost = RoutingEngine.estimate_cost(
                provider=provider,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )

            cls._validate_money(cost, "cost")

            rounding = (
                ROUND_CEILING
                if reservation
                else ROUND_HALF_UP
            )

            rounded_cost = cost.quantize(
                MONEY_PRECISION,
                rounding=rounding,
            )

            cls._validate_money(
                rounded_cost,
                "rounded_cost",
            )

            return rounded_cost

    @classmethod
    def calculate_reservation(
        cls,
        provider: ProviderMetadata,
        input_tokens: int,
        max_output_tokens: int,
    ) -> BudgetEstimate:

        cls._validate_tokens(
            input_tokens,
            "input_tokens",
        )

        cls._validate_tokens(
            max_output_tokens,
            "max_output_tokens",
        )

        if max_output_tokens == 0:
            raise InvalidUsageError(
                "max_output_tokens must be positive"
            )

        total_tokens = (
            input_tokens + max_output_tokens
        )

        cls._validate_tokens(
            total_tokens,
            "total_tokens",
        )

        estimated_cost = cls.calculate_cost(
            provider=provider,
            input_tokens=input_tokens,
            output_tokens=max_output_tokens,
            reservation=True,
        )

        return BudgetEstimate(
            input_tokens=input_tokens,
            max_output_tokens=max_output_tokens,
            total_tokens=total_tokens,
            estimated_cost_inr=estimated_cost,
        )

    @classmethod
    def calculate_actual_usage(
        cls,
        provider: ProviderMetadata,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
    ) -> ActualUsage:

        cls._validate_tokens(
            prompt_tokens,
            "prompt_tokens",
        )

        cls._validate_tokens(
            completion_tokens,
            "completion_tokens",
        )

        cls._validate_tokens(
            total_tokens,
            "total_tokens",
        )

        if total_tokens != (
            prompt_tokens + completion_tokens
        ):
            raise InvalidUsageError(
                "Provider token counts are inconsistent"
            )

        actual_cost = cls.calculate_cost(
            provider=provider,
            input_tokens=prompt_tokens,
            output_tokens=completion_tokens,
        )

        return ActualUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            actual_cost_inr=actual_cost,
        )

    @classmethod
    def calculate_available_budget(
        cls,
        budget_inr: Decimal,
        token_budget: int,
        spent_inr: Decimal,
        reserved_inr: Decimal,
        used_tokens: int,
        reserved_tokens: int,
    ) -> AvailableBudget:

        cls._validate_money(
            budget_inr,
            "budget_inr",
        )

        cls._validate_money(
            spent_inr,
            "spent_inr",
        )

        cls._validate_money(
            reserved_inr,
            "reserved_inr",
        )

        cls._validate_tokens(
            token_budget,
            "token_budget",
        )

        cls._validate_tokens(
            used_tokens,
            "used_tokens",
        )

        cls._validate_tokens(
            reserved_tokens,
            "reserved_tokens",
        )

        available_inr = (
            budget_inr
            - spent_inr
            - reserved_inr
        )

        available_tokens = (
            token_budget
            - used_tokens
            - reserved_tokens
        )

        return AvailableBudget(
            available_inr=available_inr,
            available_tokens=available_tokens,
        )

    @staticmethod
    def can_afford(
        available: AvailableBudget,
        estimate: BudgetEstimate,
    ) -> bool:

        return (
            available.available_inr > 0
            and available.available_tokens > 0
            and available.available_inr
            >= estimate.estimated_cost_inr
            and available.available_tokens
            >= estimate.total_tokens
        )


budget_calculator = BudgetCalculator()