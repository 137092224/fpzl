"""B2 反向配票的纯算法（R7-R10、R13）。

不依赖数据库和 Web 框架：输入明细行、餐补标准与策略、出差日期范围和可用发票，
输出每个格子由餐补、发票、缺票各填充多少。金额一律整数分（R14）。

找票只找“等额”的票：一张同分类票的剩余金额正好等于要找的金额，或者两张
同分类票的剩余金额相加正好相等。找不到就记缺票，不拿一张大票硬拆——明细行
的金额本来就来自真实票据，拆大票会把缺票藏起来。人工换票（swap）才允许拆。
一张票可以分到多个格子：比如同一天多行餐饮合并判定后，一张票的分摊额按行
顺序分回各行；票被用掉一部分后，剩余金额还能继续参与后面的等额匹配。
票面上的负数折扣行已经包含在价税合计里，算法只看 total_cents，且只用
total_cents > 0 的票（红字票不入池，见 R15）。
"""

from dataclasses import dataclass, field
from datetime import date

CATEGORIES = ("餐饮", "住宿", "加油", "交通", "其他")
# 明细行字段到分类的对应，顺序就是看板上从左到右的顺序
ROW_FIELDS = (
    ("meal_cents", "餐饮"),
    ("lodging_cents", "住宿"),
    ("fuel_cents", "加油"),
    ("transport_cents", "交通"),
    ("other_cents", "其他"),
)
DATE_OFF_DAYS = 30  # 票的开票日期离行日期超过这么多天，页面上给提示（R13）


@dataclass
class RowInput:
    row_no: int
    expense_date: date
    project: str = ""
    meal_cents: int = 0
    lodging_cents: int = 0
    fuel_cents: int = 0
    transport_cents: int = 0
    other_cents: int = 0
    note: str | None = None


@dataclass
class InvoiceInput:
    id: int
    category: str | None
    total_cents: int | None
    issue_date: date | None = None


@dataclass
class Allocation:
    invoice_id: int
    allocated_cents: int


@dataclass
class CellResult:
    row_no: int
    category: str
    amount_cents: int
    allowance_cents: int = 0
    invoice_cents: int = 0
    missing_cents: int = 0
    unvouchered_cents: int = 0  # 自动配票不产生无票支出，由人工标记（R6）
    allocations: list[Allocation] = field(default_factory=list)
    date_off: bool = False

    @property
    def invoice_ids(self) -> list[int]:
        return [item.invoice_id for item in self.allocations]


def match(
    rows,
    invoices,
    *,
    meal_rate_cents: int | None,
    meal_strategy: str | None,
    trip_start: date | None = None,
    trip_end: date | None = None,
) -> list[CellResult]:
    """自动配票。rows/invoices 可以是上面的 dataclass，也可以是同名字段的 dict。"""
    strategy = meal_strategy or "A"
    if strategy not in ("A", "B"):
        raise ValueError("餐补超额策略只能是 A 或 B")
    rate = max(meal_rate_cents or 0, 0)
    norm_rows = sorted((_as_row(row) for row in rows), key=lambda row: row.row_no)
    pool = _Pool([_as_invoice(item) for item in invoices], trip_start, trip_end)

    cells: list[CellResult] = []
    meal_done: set[date] = set()
    for row in norm_rows:
        for field_name, category in ROW_FIELDS:
            amount = getattr(row, field_name)
            if amount <= 0:
                continue
            if category == "餐饮":
                # 餐饮按天合计判定（R10）：同一天的多行只判定一次，结果再分回各行
                if row.expense_date in meal_done:
                    continue
                meal_done.add(row.expense_date)
                day_rows = [item for item in norm_rows if item.expense_date == row.expense_date and item.meal_cents > 0]
                cells.extend(_match_meal_day(day_rows, rate, strategy, pool))
            else:
                cells.append(_match_plain_cell(row, category, amount, pool))

    row_dates = {row.row_no: row.expense_date for row in norm_rows}
    for cell in cells:
        cell.date_off = any(
            pool.date_off(allocation.invoice_id, row_dates[cell.row_no]) for allocation in cell.allocations
        )
    # 输出顺序和明细表一致：先行号，再分类顺序，方便前端和落库直接用
    order = {category: index for index, category in enumerate(CATEGORIES)}
    cells.sort(key=lambda cell: (cell.row_no, order[cell.category]))
    return cells


def summarize(cells: list[CellResult]) -> dict:
    """格子汇总：发票、补贴（餐补）、缺票、无票支出各多少。"""
    return {
        "invoice_cents": sum(cell.invoice_cents for cell in cells),
        "allowance_cents": sum(cell.allowance_cents for cell in cells),
        "missing_cents": sum(cell.missing_cents for cell in cells),
        "unvouchered_cents": sum(cell.unvouchered_cents for cell in cells),
    }


def _match_plain_cell(row: RowInput, category: str, amount: int, pool: "_Pool") -> CellResult:
    found = pool.find(category, amount, row.expense_date)
    if found is None:
        return CellResult(row_no=row.row_no, category=category, amount_cents=amount, missing_cents=amount)
    pool.commit(found)
    return CellResult(
        row_no=row.row_no,
        category=category,
        amount_cents=amount,
        invoice_cents=amount,
        allocations=found,
    )


def _match_meal_day(day_rows: list[RowInput], rate: int, strategy: str, pool: "_Pool") -> list[CellResult]:
    """一天的餐饮判定（R7-R9），再按行顺序把餐补、发票、缺票分回各行。"""
    day = day_rows[0].expense_date
    total = sum(row.meal_cents for row in day_rows)
    allowance = invoice = missing = 0
    allocations: list[Allocation] = []
    if total <= rate:
        # 等于标准记无票餐补（R7），低于标准按实际金额记（R9），都不耗票
        allowance = total
    elif strategy == "A":
        found = pool.find("餐饮", total, day)
        if found is None:
            missing = total
        else:
            pool.commit(found)
            invoice, allocations = total, found
    else:
        # 策略 B：标准部分记餐补，超出部分找票；找不到回退整笔找票；
        # 整笔也找不到，超出部分记缺票（标准部分照常记餐补）
        excess = total - rate
        found = pool.find("餐饮", excess, day)
        if found is not None:
            pool.commit(found)
            allowance, invoice, allocations = rate, excess, found
        else:
            found = pool.find("餐饮", total, day)
            if found is not None:
                pool.commit(found)
                invoice, allocations = total, found  # 回退整笔成功时餐补为 0
            else:
                allowance, missing = rate, excess
    return _split_day(day_rows, allowance, invoice, missing, allocations)


def _split_day(
    day_rows: list[RowInput],
    allowance: int,
    invoice: int,
    missing: int,
    allocations: list[Allocation],
) -> list[CellResult]:
    """按行顺序填充：先餐补，再发票，最后缺票；发票分摊额跟着发票部分一起分。"""
    cells = []
    alloc_queue = [[item.invoice_id, item.allocated_cents] for item in allocations]
    for row in day_rows:
        rest = row.meal_cents
        cell = CellResult(row_no=row.row_no, category="餐饮", amount_cents=row.meal_cents)
        cell.allowance_cents = min(rest, allowance)
        allowance -= cell.allowance_cents
        rest -= cell.allowance_cents
        cell.invoice_cents = min(rest, invoice)
        invoice -= cell.invoice_cents
        rest -= cell.invoice_cents
        need = cell.invoice_cents
        while need > 0 and alloc_queue:
            invoice_id, available = alloc_queue[0]
            take = min(need, available)
            cell.allocations.append(Allocation(invoice_id=invoice_id, allocated_cents=take))
            alloc_queue[0][1] -= take
            need -= take
            if alloc_queue[0][1] == 0:
                alloc_queue.pop(0)
        cell.missing_cents = min(rest, missing)
        missing -= cell.missing_cents
        cells.append(cell)
    return cells


class _Pool:
    """可用发票池：跟踪每张票还剩多少没被分掉。find 只找不扣，commit 才扣，
    这样策略 B 试探“超出部分”失败后还能干净地回退到整笔。"""

    def __init__(self, invoices: list[InvoiceInput], trip_start: date | None, trip_end: date | None) -> None:
        self.trip_start = trip_start
        self.trip_end = trip_end
        self.by_id: dict[int, InvoiceInput] = {}
        self.remaining: dict[int, int] = {}
        for invoice in invoices:
            if invoice.category not in CATEGORIES or not invoice.total_cents or invoice.total_cents <= 0:
                continue
            if invoice.id in self.by_id:
                continue
            self.by_id[invoice.id] = invoice
            self.remaining[invoice.id] = invoice.total_cents

    def commit(self, allocations: list[Allocation]) -> None:
        for item in allocations:
            self.remaining[item.invoice_id] -= item.allocated_cents

    def date_off(self, invoice_id: int, row_date: date) -> bool:
        """开票日期离行日期超过 30 天，或者不在出差日期范围内，就算偏离（R13）。"""
        issue = self.by_id[invoice_id].issue_date
        if issue is None:
            return True
        if abs((issue - row_date).days) > DATE_OFF_DAYS:
            return True
        return self._in_trip(issue) is False

    def find(self, category: str, need: int, ref_date: date) -> list[Allocation] | None:
        """找票顺序（R13）：同额同日 > 同额在出差范围内 > 同额任意日期 > 两张组合等额。"""
        if need <= 0:
            return []
        singles = [
            invoice
            for invoice in self.by_id.values()
            if invoice.category == category and self.remaining[invoice.id] == need
        ]
        if singles:
            best = min(singles, key=lambda invoice: self._single_rank(invoice, ref_date))
            return [Allocation(invoice_id=best.id, allocated_cents=need)]
        return self._find_pair(category, need, ref_date)

    def _single_rank(self, invoice: InvoiceInput, ref_date: date) -> tuple:
        if invoice.issue_date == ref_date:
            tier = 0
        elif self._in_trip(invoice.issue_date):
            tier = 1
        else:
            tier = 2
        distance = abs((invoice.issue_date - ref_date).days) if invoice.issue_date else 10**9
        return (tier, distance, invoice.id)

    def _find_pair(self, category: str, need: int, ref_date: date) -> list[Allocation] | None:
        # 按剩余金额建索引，避免两两枚举；组合里优先两张都同日，其次都在出差范围内
        by_amount: dict[int, list[InvoiceInput]] = {}
        for invoice in self.by_id.values():
            rest = self.remaining[invoice.id]
            if invoice.category == category and 0 < rest < need:
                by_amount.setdefault(rest, []).append(invoice)
        best: tuple | None = None
        for amount, group in by_amount.items():
            partners = by_amount.get(need - amount)
            if not partners:
                continue
            for first in group:
                for second in partners:
                    if second.id <= first.id:
                        continue
                    rank = (self._pair_tier(first, second, ref_date), self._pair_distance(first, second, ref_date))
                    rank += (first.id, second.id)
                    if best is None or rank < best[0]:
                        best = (rank, first, second)
        if best is None:
            return None
        _, first, second = best
        return [
            Allocation(invoice_id=first.id, allocated_cents=self.remaining[first.id]),
            Allocation(invoice_id=second.id, allocated_cents=self.remaining[second.id]),
        ]

    def _pair_tier(self, first: InvoiceInput, second: InvoiceInput, ref_date: date) -> int:
        if first.issue_date == ref_date and second.issue_date == ref_date:
            return 0
        if self._in_trip(first.issue_date) and self._in_trip(second.issue_date):
            return 1
        return 2

    def _pair_distance(self, first: InvoiceInput, second: InvoiceInput, ref_date: date) -> int:
        total = 0
        for invoice in (first, second):
            total += abs((invoice.issue_date - ref_date).days) if invoice.issue_date else 10**6
        return total

    def _in_trip(self, issue: date | None) -> bool | None:
        """在出差范围内返回 True，不在返回 False；没给出差范围或没开票日期返回 None。"""
        if issue is None or self.trip_start is None or self.trip_end is None:
            return None
        return self.trip_start <= issue <= self.trip_end


def _as_row(row) -> RowInput:
    if isinstance(row, RowInput):
        return row
    if isinstance(row, dict):
        return RowInput(**{key: row[key] for key in RowInput.__dataclass_fields__ if key in row})
    return RowInput(**{key: getattr(row, key) for key in RowInput.__dataclass_fields__ if hasattr(row, key)})


def _as_invoice(invoice) -> InvoiceInput:
    if isinstance(invoice, InvoiceInput):
        return invoice
    if isinstance(invoice, dict):
        return InvoiceInput(**{key: invoice[key] for key in InvoiceInput.__dataclass_fields__ if key in invoice})
    return InvoiceInput(
        **{key: getattr(invoice, key) for key in InvoiceInput.__dataclass_fields__ if hasattr(invoice, key)}
    )
