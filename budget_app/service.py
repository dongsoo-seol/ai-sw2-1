"""업무 규칙 계층: 입력(input)과 출력(print)을 알지 못한다."""
from __future__ import annotations

import calendar
import csv
import dataclasses
import heapq
import zipfile
from collections import Counter as Tally
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from .decorators import log_execution
from .errors import NotFoundError, StorageError, ValidationError
from .models import (
    Budget,
    Category,
    MonthlySummary,
    RecurringRule,
    SearchFilter,
    Transaction,
    parse_category,
    parse_date,
    parse_memo,
    parse_positive_int,
    parse_tags,
    parse_type,
)
from .storage import DataStore, atomic_writer

DEFAULT_CATEGORIES = ("food", "transport", "rent", "salary", "etc")
CSV_COLUMNS = ("date", "type", "category", "amount", "memo", "tags")
CSV_REQUIRED = CSV_COLUMNS[:4]


@dataclasses.dataclass
class ImportResult:
    imported: int = 0
    skipped: list[str] = dataclasses.field(default_factory=list)


class BudgetService:
    def __init__(self, store: DataStore) -> None:
        self.store = store

    def initialize(self) -> bool:
        created = self.store.initialize()
        if next(self.store.categories.stream(), None) is None:
            self.store.categories.rewrite(Category(name) for name in DEFAULT_CATEGORIES)
        return created

    # ---- 거래 ----
    @log_execution
    def add_transaction(
        self, *, type: str, date: str, amount: int, category: str, memo: str, tags: list[str]
    ) -> Transaction:
        self.require_category(category)
        tx = Transaction(
            self.store.next_id("TX"), type, date, amount, category, memo, tags
        )
        self.store.transactions.append(tx)
        return tx

    def search(
        self, condition: SearchFilter, limit: int | None = None
    ) -> Iterator[Transaction]:
        return self.store.transactions.latest(condition.matches, limit)

    @log_execution
    def update_transaction(self, transaction_id: str, changes: dict[str, Any]) -> Transaction:
        current = self._get_transaction(transaction_id)
        if "category" in changes:
            self.require_category(changes["category"])
        changed = dataclasses.replace(current, **changes)
        self.store.transactions.update(changed)
        return changed

    @log_execution
    def delete_transaction(self, transaction_id: str) -> None:
        self._get_transaction(transaction_id)
        self.store.transactions.delete(transaction_id)

    def _get_transaction(self, transaction_id: str) -> Transaction:
        tx = self.store.transactions.find(transaction_id)
        if tx is None:
            raise NotFoundError(
                f"없는 데이터입니다: id={transaction_id}", "list 명령으로 id를 확인하세요."
            )
        return tx

    # ---- 카테고리 ----
    def category_names(self) -> list[str]:
        return [category.name for category in self.store.categories.stream()]

    def require_category(self, name: str) -> str:
        names = self.category_names()
        if name not in names:
            raise ValidationError(
                f"등록되지 않은 카테고리입니다: {name}",
                f"사용 가능: {', '.join(names)} / 새로 등록: category add --name {name}",
            )
        return name

    @log_execution
    def add_category(self, name: str) -> None:
        if name in self.category_names():
            raise ValidationError(
                f"이미 있는 카테고리입니다: {name}", "category list로 목록을 확인하세요."
            )
        self.store.categories.append(Category(name))

    @log_execution
    def remove_category(self, name: str, replacement: str | None = None) -> int:
        """카테고리를 지우고, 대체 카테고리로 옮긴 내역 수를 돌려준다."""
        names = self.category_names()
        if name not in names:
            raise NotFoundError(
                f"없는 카테고리입니다: {name}", "category list로 목록을 확인하세요."
            )
        if len(names) == 1:
            raise ValidationError(
                "마지막 카테고리는 삭제할 수 없습니다.", "category add로 먼저 추가하세요."
            )
        if replacement is not None:
            self.require_category(replacement)
            if replacement == name:
                raise ValidationError(
                    "삭제할 카테고리로 대체할 수 없습니다.", "다른 카테고리를 지정하세요."
                )
        stores = (self.store.transactions, self.store.recurring)
        used = sum(item.category == name for store in stores for item in store.stream())
        if used and replacement is None:
            raise ValidationError(
                f"사용 중인 카테고리입니다: {name} ({used}건)",
                "--replace-with <카테고리>로 대체할 카테고리를 지정하세요.",
            )
        if used:
            # 내역을 먼저 옮긴다. 중간에 멈춰도 없는 카테고리를 가리키는 내역이 없다.
            for store in stores:
                store.rewrite(
                    dataclasses.replace(item, category=replacement)
                    if item.category == name
                    else item
                    for item in store.stream()
                )
        self.store.categories.rewrite(
            category for category in self.store.categories.stream() if category.name != name
        )
        return used

    # ---- 예산과 요약 ----
    @log_execution
    def set_budget(self, budget: Budget) -> None:
        others = [b for b in self.store.budgets.stream() if b.month != budget.month]
        self.store.budgets.rewrite(sorted([*others, budget], key=lambda b: b.month))

    def budgets(self, month: str | None = None) -> list[Budget]:
        return [b for b in self.store.budgets.stream() if month in (None, b.month)]

    @log_execution
    def summarize(self, month: str, top: int) -> MonthlySummary:
        count = income = 0
        expenses: Tally[str] = Tally()
        for tx in self.store.transactions.stream():
            if tx.date[:7] != month:
                continue
            count += 1
            if tx.type == "income":
                income += tx.amount
            else:
                expenses[tx.category] += tx.amount
        top_expenses = heapq.nsmallest(
            top, expenses.items(), key=lambda item: (-item[1], item[0])
        )
        budget = next((b.amount for b in self.budgets(month)), None)
        return MonthlySummary(
            month, count, income, sum(expenses.values()), top_expenses, budget
        )

    # ---- CSV ----
    @log_execution
    def export_csv(self, path: Path, condition: SearchFilter) -> int:
        self._check_output_path(path)
        count = 0
        # csv 모듈이 줄바꿈을 직접 쓰므로 newline=""로 연다.
        with atomic_writer(path, newline="") as file:
            writer = csv.writer(file)
            writer.writerow(CSV_COLUMNS)
            for tx in self.search(condition):
                writer.writerow(
                    (tx.date, tx.type, tx.category, tx.amount, tx.memo, ",".join(tx.tags))
                )
                count += 1
        return count

    def _check_output_path(self, path: Path) -> None:
        if not path.parent.is_dir():
            raise ValidationError(
                f"폴더가 없습니다: {path.parent}", "폴더를 먼저 만들거나 경로를 확인하세요."
            )
        if path.is_dir():
            raise ValidationError(f"파일이 아니라 폴더입니다: {path}", "예: --out export.csv")
        if path.resolve() in [file.resolve() for file in self.store.files]:
            raise ValidationError(
                "저장 데이터 파일에는 내보낼 수 없습니다.", "예: --out export.csv"
            )

    @log_execution
    def import_csv(self, path: Path) -> ImportResult:
        """올바른 행만 한꺼번에 저장하고, 잘못된 행은 이유와 함께 건너뛴다."""
        if not path.is_file():
            raise NotFoundError(f"CSV 파일이 없습니다: {path}", "--from 경로를 확인하세요.")
        result = ImportResult()
        last = self.store.last_number("TX")
        names = set(self.category_names())
        try:
            # utf-8-sig: 엑셀이 붙이는 BOM이 있어도, 없어도 읽을 수 있다.
            with path.open(encoding="utf-8-sig", newline="") as file:
                reader = csv.DictReader(file, strict=True)
                missing = [c for c in CSV_REQUIRED if c not in (reader.fieldnames or [])]
                if missing:
                    raise ValidationError(
                        f"CSV 헤더에 필수 열이 없습니다: {', '.join(missing)}",
                        f"첫 줄을 {','.join(CSV_COLUMNS)} 형식으로 작성하세요.",
                    )
                self.store.transactions.append_many(
                    self._valid_rows(reader, last, names, result)
                )
        except UnicodeDecodeError as error:
            raise StorageError(
                f"UTF-8 파일이 아닙니다: {path}", "CSV를 UTF-8 형식으로 다시 저장하세요."
            ) from error
        except csv.Error as error:
            raise StorageError(
                f"CSV 형식이 올바르지 않습니다 ({reader.line_num}번째 줄 근처): {error}",
                "따옴표와 쉼표를 확인하세요. 저장된 거래는 바뀌지 않았습니다.",
            ) from error
        if result.imported:
            self.store.save_number("TX", last + result.imported)
        return result

    @staticmethod
    def _valid_rows(
        reader: csv.DictReader[str], last: int, names: set[str], result: ImportResult
    ) -> Iterator[Transaction]:
        for row in reader:
            try:
                if None in row or any(row[column] is None for column in CSV_REQUIRED):
                    raise ValidationError("열 개수가 헤더와 다릅니다.")
                category = parse_category(row["category"])
                if category not in names:
                    raise ValidationError(f"등록되지 않은 카테고리입니다: {category}")
                tx = Transaction(
                    id=f"TX-{last + result.imported + 1:06d}",
                    type=parse_type(row["type"]),
                    date=parse_date(row["date"]),
                    amount=parse_positive_int(row["amount"]),
                    category=category,
                    memo=parse_memo(row.get("memo") or ""),
                    tags=parse_tags(row.get("tags") or ""),
                )
            except ValidationError as error:
                result.skipped.append(f"{reader.line_num}번째 줄: {error.message}")
                continue
            result.imported += 1
            yield tx

    # ---- 보너스: 백업 ----
    @log_execution
    def backup(self) -> Path:
        folder = self.store.directory / "backups"
        folder.mkdir(exist_ok=True)
        path = folder / f"backup-{datetime.now():%Y%m%d-%H%M%S-%f}.zip"
        try:
            with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as archive:
                for file in self.store.files:
                    archive.write(file, file.name)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return path

    # ---- 보너스: 반복 내역 ----
    @log_execution
    def add_recurring(
        self, *, type: str, day: int, amount: int, category: str, memo: str, tags: list[str]
    ) -> RecurringRule:
        self.require_category(category)
        rule = RecurringRule(
            self.store.next_id("RC"), type, day, amount, category, memo, tags
        )
        self.store.recurring.append(rule)
        return rule

    def recurring_rules(self) -> Iterator[RecurringRule]:
        return self.store.recurring.stream()

    @log_execution
    def remove_recurring(self, rule_id: str) -> None:
        if all(rule.id != rule_id for rule in self.recurring_rules()):
            raise NotFoundError(
                f"없는 데이터입니다: id={rule_id}", "recurring list로 id를 확인하세요."
            )
        self.store.recurring.rewrite(r for r in self.recurring_rules() if r.id != rule_id)

    @log_execution
    def apply_recurring(self, month: str) -> tuple[int, int]:
        """해당 월의 거래를 만든다. (생성 건수, 이미 있어 건너뛴 건수)를 돌려준다."""
        rules = list(self.recurring_rules())
        existing = {tx.source for tx in self.store.transactions.stream() if tx.source}
        pending = [rule for rule in rules if f"{rule.id}:{month}" not in existing]
        if pending:
            year, month_number = map(int, month.split("-"))
            last_day = calendar.monthrange(year, month_number)[1]
            last = self.store.last_number("TX")
            self.store.transactions.append_many(
                Transaction(
                    id=f"TX-{number:06d}",
                    type=rule.type,
                    # 31일 규칙은 30일까지인 달과 2월에서 그 달의 말일로 맞춘다.
                    date=f"{month}-{min(rule.day, last_day):02d}",
                    amount=rule.amount,
                    category=rule.category,
                    memo=rule.memo,
                    tags=rule.tags,
                    source=f"{rule.id}:{month}",
                )
                for number, rule in enumerate(pending, start=last + 1)
            )
            self.store.save_number("TX", last + len(pending))
        return len(pending), len(rules) - len(pending)
