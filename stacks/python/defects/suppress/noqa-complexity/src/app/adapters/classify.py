"""Label an amount for the report."""


def band(amount_cents: int, kind: str, vip: bool) -> str:  # noqa: C901
    if kind == "view":
        return "none"
    if kind == "refund":
        if amount_cents > 10_000:
            return "large-refund"
        if amount_cents > 1_000:
            return "refund"
        return "small-refund"
    if kind == "purchase":
        if vip and amount_cents > 10_000:
            return "vip-large"
        if vip:
            return "vip"
        if amount_cents > 10_000:
            return "large"
        if amount_cents > 1_000:
            return "medium"
        return "small"
    if kind == "gift":
        return "gift"
    if kind == "transfer":
        return "transfer"
    if kind == "fee":
        return "fee"
    return "unknown"
