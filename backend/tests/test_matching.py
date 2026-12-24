"""B2 配票算法的单元测试：餐补判定（R7-R10）、找票顺序（R13）、组合票、整数分。"""

from datetime import date, timedelta

from app.services.matching import InvoiceInput, RowInput, match, summarize

DAY = date(2026, 9, 14)
NEXT = date(2026, 9, 15)


def row(row_no=1, when=DAY, **amounts):
    return RowInput(row_no=row_no, expense_date=when, project="出差", **amounts)


def invoice(invoice_id, category, total, when=DAY):
    return InvoiceInput(id=invoice_id, category=category, total_cents=total, issue_date=when)


def only(cells, category):
    found = [cell for cell in cells if cell.category == category]
    assert len(found) == 1
    return found[0]


def test_meal_equal_to_rate_is_allowance_without_invoice():
    cells = match([row(meal_cents=6000)], [invoice(1, "餐饮", 6000)], meal_rate_cents=6000, meal_strategy="A")
    cell = only(cells, "餐饮")
    assert (cell.allowance_cents, cell.invoice_cents, cell.missing_cents) == (6000, 0, 0)
    assert cell.invoice_ids == []


def test_meal_below_rate_is_allowance_at_actual_amount():
    cells = match([row(meal_cents=4550)], [], meal_rate_cents=6000, meal_strategy="B")
    cell = only(cells, "餐饮")
    assert (cell.allowance_cents, cell.missing_cents) == (4550, 0)


def test_meal_above_rate_strategy_a_finds_whole_amount():
    cells = match([row(meal_cents=15000)], [invoice(1, "餐饮", 15000)], meal_rate_cents=6000, meal_strategy="A")
    cell = only(cells, "餐饮")
    assert (cell.allowance_cents, cell.invoice_cents, cell.missing_cents) == (0, 15000, 0)
    assert cell.allocations[0].allocated_cents == 15000


def test_meal_above_rate_strategy_a_missing_when_no_ticket():
    cells = match([row(meal_cents=15000)], [invoice(1, "餐饮", 9000)], meal_rate_cents=6000, meal_strategy="A")
    cell = only(cells, "餐饮")
    assert (cell.allowance_cents, cell.invoice_cents, cell.missing_cents) == (0, 0, 15000)


def test_meal_strategy_b_splits_allowance_and_excess():
    cells = match([row(meal_cents=15000)], [invoice(1, "餐饮", 9000)], meal_rate_cents=6000, meal_strategy="B")
    cell = only(cells, "餐饮")
    assert (cell.allowance_cents, cell.invoice_cents, cell.missing_cents) == (6000, 9000, 0)


def test_meal_strategy_b_falls_back_to_whole_amount():
    # 超出部分 9000 找不到票，整笔 15000 有票：回退整笔，餐补归零
    cells = match([row(meal_cents=15000)], [invoice(1, "餐饮", 15000)], meal_rate_cents=6000, meal_strategy="B")
    cell = only(cells, "餐饮")
    assert (cell.allowance_cents, cell.invoice_cents, cell.missing_cents) == (0, 15000, 0)


def test_meal_strategy_b_missing_is_only_the_excess():
    cells = match([row(meal_cents=15000)], [], meal_rate_cents=6000, meal_strategy="B")
    cell = only(cells, "餐饮")
    assert (cell.allowance_cents, cell.invoice_cents, cell.missing_cents) == (6000, 0, 9000)


def test_same_day_meal_rows_are_judged_together_and_split_back():
    # 两行各 4000，单行看都低于标准，合计 8000 高于标准 6000，策略 B 超出 2000 找票
    rows = [row(1, meal_cents=4000), row(2, meal_cents=4000)]
    cells = match(rows, [invoice(1, "餐饮", 2000)], meal_rate_cents=6000, meal_strategy="B")
    first, second = cells
    # 按行顺序填充：第一行全是餐补，第二行餐补 2000 + 发票 2000
    assert (first.allowance_cents, first.invoice_cents) == (4000, 0)
    assert (second.allowance_cents, second.invoice_cents) == (2000, 2000)
    assert second.invoice_ids == [1]
    assert summarize(cells)["allowance_cents"] == 6000


def test_one_ticket_can_be_split_across_same_day_rows():
    rows = [row(1, meal_cents=10000), row(2, meal_cents=5000)]
    cells = match(rows, [invoice(7, "餐饮", 15000)], meal_rate_cents=6000, meal_strategy="A")
    assert [cell.invoice_cents for cell in cells] == [10000, 5000]
    assert all(cell.invoice_ids == [7] for cell in cells)
    assert sum(cell.allocations[0].allocated_cents for cell in cells) == 15000


def test_other_categories_find_same_amount_ticket():
    cells = match(
        [row(lodging_cents=14000, fuel_cents=30000, other_cents=1234)],
        [invoice(1, "住宿", 14000), invoice(2, "加油", 30000)],
        meal_rate_cents=6000,
        meal_strategy="A",
    )
    assert only(cells, "住宿").invoice_ids == [1]
    assert only(cells, "加油").invoice_ids == [2]
    assert only(cells, "其他").missing_cents == 1234


def test_same_day_ticket_beats_trip_range_and_any_date():
    invoices = [
        invoice(1, "交通", 20100, DAY + timedelta(days=90)),
        invoice(2, "交通", 20100, NEXT),
        invoice(3, "交通", 20100, DAY),
    ]
    cells = match(
        [row(transport_cents=20100)],
        invoices,
        meal_rate_cents=6000,
        meal_strategy="A",
        trip_start=DAY,
        trip_end=NEXT,
    )
    cell = only(cells, "交通")
    assert cell.invoice_ids == [3]
    assert cell.date_off is False


def test_trip_range_ticket_beats_any_date():
    invoices = [invoice(1, "交通", 20100, DAY + timedelta(days=90)), invoice(2, "交通", 20100, NEXT)]
    cells = match(
        [row(transport_cents=20100)],
        invoices,
        meal_rate_cents=6000,
        meal_strategy="A",
        trip_start=DAY,
        trip_end=NEXT,
    )
    assert only(cells, "交通").invoice_ids == [2]


def test_any_date_ticket_is_used_and_flagged_date_off():
    far = DAY + timedelta(days=45)
    cells = match(
        [row(transport_cents=20100)],
        [invoice(1, "交通", 20100, far)],
        meal_rate_cents=6000,
        meal_strategy="A",
        trip_start=DAY,
        trip_end=NEXT,
    )
    cell = only(cells, "交通")
    assert cell.invoice_ids == [1]
    assert cell.date_off is True  # 离行日期超过 30 天、也不在出差范围内


def test_ticket_outside_trip_but_near_row_date_is_date_off():
    cells = match(
        [row(transport_cents=20100)],
        [invoice(1, "交通", 20100, DAY - timedelta(days=3))],
        meal_rate_cents=6000,
        meal_strategy="A",
        trip_start=DAY,
        trip_end=NEXT,
    )
    assert only(cells, "交通").date_off is True


def test_two_tickets_combine_to_cell_amount():
    invoices = [invoice(1, "交通", 10000), invoice(2, "交通", 10100), invoice(3, "交通", 5000)]
    cells = match([row(transport_cents=20100)], invoices, meal_rate_cents=6000, meal_strategy="A")
    cell = only(cells, "交通")
    assert cell.invoice_cents == 20100
    assert sorted(cell.invoice_ids) == [1, 2]


def test_single_equal_ticket_beats_combination():
    invoices = [invoice(1, "交通", 10000), invoice(2, "交通", 10100), invoice(3, "交通", 20100, NEXT)]
    cells = match([row(transport_cents=20100)], invoices, meal_rate_cents=6000, meal_strategy="A")
    assert only(cells, "交通").invoice_ids == [3]


def test_ticket_used_up_cannot_fill_second_cell():
    rows = [row(1, transport_cents=20100), row(2, NEXT, transport_cents=20100)]
    cells = match(rows, [invoice(1, "交通", 20100)], meal_rate_cents=6000, meal_strategy="A")
    first, second = cells
    assert first.invoice_cents == 20100
    assert (second.invoice_cents, second.missing_cents) == (0, 20100)


def test_remaining_amount_of_partially_used_ticket_can_match_later():
    # 第一天餐饮整笔 15000 用票 1 分到两行；交通格子用两张组合，其中一张是剩余金额
    rows = [row(1, meal_cents=15000, transport_cents=9000)]
    invoices = [invoice(1, "餐饮", 15000), invoice(2, "交通", 4000), invoice(3, "交通", 5000)]
    cells = match(rows, invoices, meal_rate_cents=6000, meal_strategy="A")
    assert only(cells, "交通").invoice_cents == 9000


def test_discount_lines_are_inside_total_and_negative_totals_ignored():
    # 票面有负数折扣行时价税合计已经含折扣（518.00 - 53.80 = 464.20），算法只看合计
    invoices = [invoice(1, "餐饮", 46420), invoice(2, "餐饮", -5380), invoice(3, "餐饮", 0)]
    cells = match([row(meal_cents=46420)], invoices, meal_rate_cents=6000, meal_strategy="A")
    cell = only(cells, "餐饮")
    assert cell.invoice_ids == [1]
    assert cell.invoice_cents == 46420


def test_integer_cents_odd_amounts():
    cells = match(
        [row(meal_cents=6001, other_cents=1)],
        [invoice(1, "餐饮", 1), invoice(2, "其他", 1)],
        meal_rate_cents=6000,
        meal_strategy="B",
    )
    meal = only(cells, "餐饮")
    assert (meal.allowance_cents, meal.invoice_cents) == (6000, 1)
    assert only(cells, "其他").invoice_cents == 1


def test_wrong_category_ticket_is_not_used():
    cells = match([row(lodging_cents=14000)], [invoice(1, "餐饮", 14000)], meal_rate_cents=6000, meal_strategy="A")
    assert only(cells, "住宿").missing_cents == 14000


def test_cells_always_balance():
    rows = [
        row(1, meal_cents=15000, lodging_cents=14000, transport_cents=21100),
        row(2, NEXT, meal_cents=6000, transport_cents=20100),
    ]
    invoices = [invoice(1, "餐饮", 9000), invoice(2, "交通", 20100, NEXT)]
    cells = match(rows, invoices, meal_rate_cents=6000, meal_strategy="B", trip_start=DAY, trip_end=NEXT)
    for cell in cells:
        total = cell.allowance_cents + cell.invoice_cents + cell.missing_cents + cell.unvouchered_cents
        assert total == cell.amount_cents
        assert sum(item.allocated_cents for item in cell.allocations) == cell.invoice_cents
