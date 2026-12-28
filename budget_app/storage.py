"""저장소 계층: JSONL 파일 읽기와 쓰기만 담당한다."""
from __future__ import annotations

import heapq
import itertools
import json
import os
import tempfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generic, Protocol, TextIO, TypeVar

from .errors import AppError, StorageError
from .models import Budget, Category, Counter, RecurringRule, Transaction, id_number

SORT_CHUNK_SIZE = 10_000


class Record(Protocol):
    def to_dict(self) -> dict[str, Any]: ...


T = TypeVar("T", bound=Record)


@contextmanager
def atomic_writer(path: Path, newline: str = "\n") -> Iterator[TextIO]:
    """임시 파일에 모두 쓴 뒤 교체한다. 도중에 실패하면 원본이 그대로 남는다."""
    descriptor, name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary = Path(name)
    try:
        with open(descriptor, "w", encoding="utf-8", newline=newline) as file:
            yield file
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def to_line(record: Record) -> str:
    return json.dumps(record.to_dict(), ensure_ascii=False) + "\n"


class JsonlStore(Generic[T]):
    """한 줄에 레코드 하나를 담는 JSONL 파일."""

    def __init__(self, path: Path, decode: Callable[[dict[str, Any]], T]) -> None:
        self.path = path
        self._decode = decode

    def stream(self) -> Iterator[T]:
        """파일 전체를 올리지 않고 한 줄씩 읽어 넘기는 제너레이터."""
        with self.path.open(encoding="utf-8") as file:
            number = 0
            try:
                for number, line in enumerate(file, start=1):
                    if line.strip():
                        yield self._decode(json.loads(line))
            except (ValueError, KeyError, TypeError, AttributeError, AppError) as error:
                # 손상된 줄을 건너뛰면 다음 재작성 때 사라지므로 멈추고 알린다.
                raise StorageError(
                    f"저장 파일이 손상되었습니다: {self.path} ({number}번째 줄 근처)",
                    "해당 줄을 고치거나 백업 파일로 복구하세요.",
                ) from error

    def rewrite(self, records: Iterable[T]) -> None:
        with atomic_writer(self.path) as file:
            for record in records:
                file.write(to_line(record))

    def append(self, record: T) -> None:
        with self.path.open("a+b") as file:
            # 직접 편집해 마지막 줄바꿈이 없으면 두 레코드가 붙지 않게 보완한다.
            if file.seek(0, os.SEEK_END) > 0:
                file.seek(-1, os.SEEK_END)
                if file.read(1) != b"\n":
                    file.write(b"\n")
            file.write(to_line(record).encode("utf-8"))
            file.flush()
            os.fsync(file.fileno())

    def append_many(self, records: Iterable[T]) -> None:
        """전부 저장되거나 하나도 저장되지 않게 한 번에 추가한다."""
        self.rewrite(itertools.chain(self.stream(), records))


class TransactionRepository(JsonlStore[Transaction]):
    def __init__(self, path: Path) -> None:
        super().__init__(path, Transaction.from_dict)

    def find(self, transaction_id: str) -> Transaction | None:
        return next((tx for tx in self.stream() if tx.id == transaction_id), None)

    def update(self, changed: Transaction) -> None:
        self.rewrite(changed if tx.id == changed.id else tx for tx in self.stream())

    def delete(self, transaction_id: str) -> None:
        self.rewrite(tx for tx in self.stream() if tx.id != transaction_id)

    def latest(
        self, matches: Callable[[Transaction], bool], limit: int | None = None
    ) -> Iterator[Transaction]:
        """조건에 맞는 거래를 최신순으로 하나씩 넘긴다."""
        selected = (tx for tx in self.stream() if matches(tx))
        if limit is not None:
            # 상위 limit개만 기억하므로 파일이 커도 메모리 사용량이 일정하다.
            yield from heapq.nlargest(limit, selected, key=lambda tx: tx.sort_key)
        else:
            yield from self._external_sort(selected)

    @staticmethod
    def _external_sort(records: Iterator[Transaction]) -> Iterator[Transaction]:
        """외부 정렬: 일정 개수씩 정렬해 임시 파일에 두고, 읽으면서 합친다."""

        def read_run(file: TextIO) -> Iterator[Transaction]:
            file.seek(0)
            for line in file:
                yield Transaction.from_dict(json.loads(line))

        runs: list[TextIO] = []
        try:
            while chunk := list(itertools.islice(records, SORT_CHUNK_SIZE)):
                chunk.sort(key=lambda tx: tx.sort_key, reverse=True)
                if not runs and len(chunk) < SORT_CHUNK_SIZE:
                    yield from chunk  # 한 묶음뿐이면 임시 파일이 필요 없다.
                    return
                run = tempfile.TemporaryFile("w+", encoding="utf-8", newline="\n")
                runs.append(run)
                run.writelines(to_line(tx) for tx in chunk)
            yield from heapq.merge(
                *(read_run(run) for run in runs),
                key=lambda tx: tx.sort_key,
                reverse=True,
            )
        finally:
            for run in runs:
                run.close()


class DataStore:
    """데이터 폴더 하나에 속한 저장 파일을 묶어 관리한다."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.transactions = TransactionRepository(directory / "transactions.jsonl")
        self.categories = JsonlStore(directory / "categories.jsonl", Category.from_dict)
        self.budgets = JsonlStore(directory / "budgets.jsonl", Budget.from_dict)
        self.recurring = JsonlStore(
            directory / "recurring.jsonl", RecurringRule.from_dict
        )
        self.counters = JsonlStore(directory / "counters.jsonl", Counter.from_dict)

    @property
    def files(self) -> list[Path]:
        return [
            store.path
            for store in (
                self.transactions,
                self.categories,
                self.budgets,
                self.recurring,
                self.counters,
            )
        ]

    def initialize(self) -> bool:
        """없는 파일을 만든다. 거래 파일을 새로 만들었으면 True."""
        self.directory.mkdir(parents=True, exist_ok=True)
        created = not self.transactions.path.exists()
        for path in self.files:
            path.touch(exist_ok=True)
        return created

    def last_number(self, prefix: str) -> int:
        """발급 기록과 실제 데이터 중 큰 번호를 쓴다(기록 파일이 지워져도 안전)."""
        store = self.transactions if prefix == "TX" else self.recurring
        used = max((id_number(item.id) for item in store.stream()), default=0)
        saved = max((c.last for c in self.counters.stream() if c.name == prefix), default=0)
        return max(used, saved)

    def save_number(self, prefix: str, last: int) -> None:
        others = [c for c in self.counters.stream() if c.name != prefix]
        self.counters.rewrite([*others, Counter(prefix, last)])

    def next_id(self, prefix: str) -> str:
        number = self.last_number(prefix) + 1
        self.save_number(prefix, number)
        return f"{prefix}-{number:06d}"
