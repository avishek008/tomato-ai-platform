class BudgetError(Exception):
    """Base exception for budget management errors."""


class InsufficientINRBudgetError(BudgetError):
    """The team does not have sufficient INR budget."""


class InsufficientTokenBudgetError(BudgetError):
    """The team does not have sufficient token budget."""


class BudgetUsageNotFoundError(BudgetError):
    """The team budget usage record is missing."""


class ReservationNotFoundError(BudgetError):
    """The requested reservation does not exist."""


class InvalidReservationStateError(BudgetError):
    """The requested reservation transition is invalid."""


class InvalidUsageError(BudgetError):
    """Provider usage or pricing information is invalid."""