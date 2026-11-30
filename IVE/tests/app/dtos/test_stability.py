from __future__ import annotations

from GAVEL.app.dtos.stability import ItemStability, StabilityState, number_order


def _item(name: str, number: str | None = None) -> ItemStability:
    return ItemStability(
        name=name,
        state=StabilityState.PASS,
        runs_agreed=1,
        runs_total=1,
        runs_broke=0,
        submissions_total=1,
        affected=(),
        number=number,
    )


def test_the_label_puts_the_number_before_the_name():
    assert _item("Adds", "5.1").label == "5.1 Adds"
    assert _item("Adds").label == "Adds"
    assert _item("Adds", "").label == "Adds"


def test_numbers_order_part_by_part_as_numbers():
    numbers = ["10.1", "5.10", "5.2", "5", "5.2.1"]

    assert sorted(numbers, key=lambda n: number_order(n, "x")) == [
        "5",
        "5.2",
        "5.2.1",
        "5.10",
        "10.1",
    ]


def test_a_shared_number_falls_back_to_the_name_and_no_number_goes_last():
    items = [_item("zeta"), _item("Beta", "11.6"), _item("alpha", "11.6"), _item("Alpha")]

    assert [i.label for i in sorted(items, key=lambda i: i.order)] == [
        "11.6 alpha",
        "11.6 Beta",
        "Alpha",
        "zeta",
    ]


def test_a_number_that_is_not_all_digits_still_sorts():
    numbers = ["2.b", "2.a", "2.1", "1"]

    assert sorted(numbers, key=lambda n: number_order(n, "x")) == ["1", "2.1", "2.a", "2.b"]
