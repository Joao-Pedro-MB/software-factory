from app.domain.pricing import discount_cents


def test_discount_runs_for_every_branch() -> None:
    discount_cents(50, 1)
    discount_cents(20_000, 12)
    discount_cents(500, 3)
