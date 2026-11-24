import polars as pl


class DayCheckFailure(Exception):  # noqa: N818
    def __init__(
        self,
        check: str,
        decision: int | None,
        row_count: int,
        sample: list[dict[str, str | None]],
    ) -> None:
        super().__init__(f"{check} (decision {decision}): {row_count} rows")
        self.check = check
        self.decision = decision
        self.row_count = row_count
        self.sample = sample

    def __reduce__(
        self,
    ) -> tuple[
        type[DayCheckFailure], tuple[str, int | None, int, list[dict[str, str | None]]]
    ]:
        return (type(self), (self.check, self.decision, self.row_count, self.sample))


def fail_if(
    raw: pl.DataFrame, bad: pl.Series | pl.Expr, check: str, decision: int | None
) -> None:
    mask = (raw.select(bad).to_series() if isinstance(bad, pl.Expr) else bad).fill_null(
        value=True
    )
    row_count = int(mask.sum())
    if row_count:
        sample = raw.filter(mask).head(10).select(pl.all().cast(pl.String)).to_dicts()
        raise DayCheckFailure(check, decision, row_count, sample)
