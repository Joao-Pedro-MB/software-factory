from app.domain.pricing import discount_cents


def test_a_small_single_item_has_no_discount() -> None:
    assert discount_cents(50, 1) == 0
    discount_cents(20_000, 12)
    discount_cents(500, 3)
