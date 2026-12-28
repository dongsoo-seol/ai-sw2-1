"""출력 형식 계층: 외부 라이브러리 없이 표를 정렬한다."""
from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Iterator, Sequence

from .models import Budget, MonthlySummary, RecurringRule, Transaction

Column = tuple[str, int, str]  # (제목, 너비, 정렬 "<" 또는 ">")

TRANSACTION_COLUMNS: tuple[Column, ...] = (
    ("ID", 9, "<"),
    ("날짜", 10, "<"),
    ("타입", 7, "<"),
    ("카테고리", 12, "<"),
    ("금액", 19, ">"),
    ("메모", 30, "<"),
    ("태그", 0, "<"),
)
RECURRING_COLUMNS: tuple[Column, ...] = (
    ("ID", 9, "<"),
    ("매월", 4, ">"),
    *TRANSACTION_COLUMNS[2:],
)


def display_width(text: str) -> int:
    """한글처럼 터미널에서 두 칸을 차지하는 글자를 2로 센다."""
    return sum(
        0 if unicodedata.combining(char)
        else 2 if unicodedata.east_asian_width(char) in "WF"
        else 1
        for char in text
    )


def shorten(text: str, width: int) -> str:
    """너비를 넘는 글자는 …로 줄인다. 원본 데이터는 바뀌지 않는다."""
    if display_width(text) <= width:
        return text
    while display_width(text) > width - 1:
        text = text[:-1]
    return text + "…"


def _row(values: Sequence[str], columns: Sequence[Column]) -> str:
    cells = []
    for value, (_, width, align) in zip(values, columns, strict=True):
        if width:  # 너비 0은 마지막 열(태그)로, 줄이지 않는다.
            value = shorten(value, width)
        padding = " " * max(0, width - display_width(value))
        cells.append(padding + value if align == ">" else value + padding)
    return " | ".join(cells).rstrip()


def _table(rows: Iterable[Sequence[str]], columns: Sequence[Column]) -> Iterator[str]:
    """너비가 고정이라 전체 행을 모으지 않고 한 줄씩 출력할 수 있다."""
    for index, row in enumerate(rows):
        if index == 0:
            yield _row([title for title, _, _ in columns], columns)
            yield "-+-".join("-" * max(width, 4) for _, width, _ in columns)
        yield _row(row, columns)


def transaction_table(transactions: Iterable[Transaction]) -> Iterator[str]:
    return _table(
        (
            (t.id, t.date, t.type, t.category, f"{t.amount:,}", t.memo, ",".join(t.tags))
            for t in transactions
        ),
        TRANSACTION_COLUMNS,
    )


def recurring_table(rules: Iterable[RecurringRule]) -> Iterator[str]:
    return _table(
        (
            (r.id, f"{r.day}일", r.type, r.category, f"{r.amount:,}", r.memo, ",".join(r.tags))
            for r in rules
        ),
        RECURRING_COLUMNS,
    )


def budget_line(budget: Budget) -> str:
    return f"{budget.month} 예산 {budget.amount:,}원"


def summary_lines(summary: MonthlySummary) -> Iterator[str]:
    yield f"[{summary.month} 요약]"
    if summary.count == 0:
        yield "데이터 없음"
    else:
        yield f"총 수입: {summary.income:,}원"
        yield f"총 지출: {summary.expense:,}원"
        yield f"잔액: {summary.balance:,}원"
    if summary.budget is not None:
        rate = summary.expense / summary.budget * 100
        yield f"예산: {summary.budget:,}원 (사용률 {rate:.1f}%)"
        if summary.expense > summary.budget:
            yield f"[경고] 예산을 {summary.expense - summary.budget:,}원 초과했습니다."
    if summary.top_expenses:
        yield ""
        yield f"지출 TOP {len(summary.top_expenses)}"
        for rank, (category, amount) in enumerate(summary.top_expenses, start=1):
            yield f"{rank}) {category} {amount:,}원"
