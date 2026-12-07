from app.application.summary import total_cents


def test_total_cents_adds_the_amounts() -> None:
    assert total_cents([100, 250]) == 350
