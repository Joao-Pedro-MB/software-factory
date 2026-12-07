"""Walk nested rows."""


def count_positive(grid: list[list[list[list[int]]]]) -> int:
    total = 0
    for plane in grid:
        for row in plane:
            for cell in row:
                for value in cell:
                    if value > 0:
                        total += 1
    return total
