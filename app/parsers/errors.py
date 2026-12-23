class ParseError(ValueError):
    """A required field is absent or malformed. The message never echoes the value."""

    def __init__(self, field: str, problem: str = "is missing or invalid") -> None:
        super().__init__(f"field '{field}' {problem}")
        self.field = field
