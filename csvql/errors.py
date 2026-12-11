class CsvqlError(Exception):
    """An expected query or CSV input error that can be shown to the user."""


class NumericAggregateError(CsvqlError):
    """A SUM or AVG encountered nonnumeric text in a participating row."""

    def __init__(self, aggregate, value):
        self.value = value
        super().__init__(f"{aggregate} requires numeric values; got {value!r}")
