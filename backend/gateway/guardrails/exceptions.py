class RedactionError(ValueError):
    """A request cannot be safely transformed without changing its structure."""

    def __init__(self):
        super().__init__("Unable to sanitize request")
