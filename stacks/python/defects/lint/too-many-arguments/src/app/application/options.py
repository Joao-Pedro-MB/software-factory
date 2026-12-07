"""Query options."""


def build_query(kind: str, user: str, since: str, until: str, limit: int, offset: int) -> str:
    return f"{kind}/{user}/{since}/{until}/{limit}/{offset}"
