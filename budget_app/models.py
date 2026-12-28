"""데이터 구조(dataclass)와 입력 검증 규칙."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

from .errors import ValidationError

TYPES = ("income", "expense")
MAX_CATEGORY_LENGTH = 20


def parse_date(text: str) -> str:
    value = text.strip()
    try:
        # Python 3.11+의 fromisoformat은 20240115도 허용하므로 형식을 먼저 확인한다.
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError
        date.fromisoformat(value)
    except ValueError:
        raise ValidationError(
            "날짜 형식이 올바르지 않습니다 (YYYY-MM-DD).", "예: 2024-01-15"
        ) from None
    return value


def parse_month(text: str) -> str:
    value = text.strip()
    try:
        parse_date(f"{value}-01")
    except ValidationError:
        raise ValidationError(
            "월 형식이 올바르지 않습니다 (YYYY-MM).", "예: 2024-01"
        ) from None
    return value


def parse_type(text: str) -> str:
    value = text.strip().lower()
    if value not in TYPES:
        raise ValidationError(
            "타입은 income 또는 expense여야 합니다.",
            "수입은 income, 지출은 expense를 입력하세요.",
        )
    return value


def parse_positive_int(text: str, label: str = "금액") -> int:
    value = text.strip()
    if not re.fullmatch(r"[0-9]{1,15}", value) or int(value) == 0:
        raise ValidationError(
            f"{label}은(는) 1 이상의 정수여야 합니다 (최대 15자리).",
            "쉼표나 단위 없이 숫자만 입력하세요. 예: 15000",
        )
    return int(value)


def parse_day(text: str) -> int:
    value = parse_positive_int(text, "날짜(일)")
    if value > 31:
        raise ValidationError("날짜(일)는 1~31 사이여야 합니다.", "예: 25")
    return value


def parse_category(text: str) -> str:
    value = text.strip()
    if not value or len(value) > MAX_CATEGORY_LENGTH or not value.isprintable():
        raise ValidationError(
            f"카테고리명은 1~{MAX_CATEGORY_LENGTH}자여야 합니다.", "예: food"
        )
    return value


def parse_memo(text: str) -> str:
    """한 거래가 한 줄로 출력되도록 줄바꿈과 연속 공백을 정리한다."""
    return " ".join(text.split())


def parse_tags(text: str) -> list[str]:
    """쉼표로 나눈 뒤 빈 값과 중복을 없앤다(입력 순서 유지)."""
    tags = (parse_memo(tag) for tag in text.split(","))
    return list(dict.fromkeys(tag for tag in tags if tag))


def _parse_id(value: Any, prefix: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(prefix + r"-[0-9]{6,15}", value):
        raise ValueError(f"id 형식 오류: {value!r}")
    return value


def _stored_tags(value: Any) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(tag, str) for tag in value):
        raise ValueError("tags는 문자열 목록이어야 합니다")
    return value


def id_number(item_id: str) -> int:
    """TX-000012 -> 12"""
    return int(item_id.split("-")[1])


@dataclass(frozen=True)
class Transaction:
    id: str
    type: str
    date: str
    amount: int
    category: str
    memo: str
    tags: list[str]
    # 반복 내역이 만든 거래면 "RC-000001:2024-01". 같은 달 중복 생성을 막는다.
    source: str = ""

    @property
    def sort_key(self) -> tuple[str, int]:
        return self.date, id_number(self.id)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Transaction:
        return cls(
            id=_parse_id(data["id"], "TX"),
            type=parse_type(data["type"]),
            date=parse_date(data["date"]),
            amount=parse_positive_int(str(data["amount"])),
            category=parse_category(data["category"]),
            memo=parse_memo(data.get("memo", "")),
            tags=_stored_tags(data.get("tags", [])),
            source=str(data.get("source", "")),
        )


@dataclass(frozen=True)
class Category:
    name: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Category:
        return cls(parse_category(data["name"]))


@dataclass(frozen=True)
class Budget:
    month: str
    amount: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Budget:
        return cls(parse_month(data["month"]), parse_positive_int(str(data["amount"])))


@dataclass(frozen=True)
class RecurringRule:
    id: str
    type: str
    day: int
    amount: int
    category: str
    memo: str
    tags: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RecurringRule:
        return cls(
            id=_parse_id(data["id"], "RC"),
            type=parse_type(data["type"]),
            day=parse_day(str(data["day"])),
            amount=parse_positive_int(str(data["amount"])),
            category=parse_category(data["category"]),
            memo=parse_memo(data.get("memo", "")),
            tags=_stored_tags(data.get("tags", [])),
        )


@dataclass(frozen=True)
class Counter:
    """마지막으로 발급한 번호. 삭제한 id를 다시 쓰지 않기 위해 저장한다."""

    name: str
    last: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Counter:
        return cls(str(data["name"]), int(data["last"]))


@dataclass(frozen=True)
class SearchFilter:
    """검색·내보내기 조건. None인 조건은 검사하지 않는다."""

    date_from: str | None = None
    date_to: str | None = None
    month: str | None = None
    category: str | None = None
    type: str | None = None
    query: str | None = None
    tag: str | None = None

    def __post_init__(self) -> None:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValidationError(
                "시작일이 종료일보다 늦습니다.", "--from과 --to의 순서를 확인하세요."
            )

    def matches(self, tx: Transaction) -> bool:
        # YYYY-MM-DD 문자열은 사전 순서와 날짜 순서가 같아 그대로 비교할 수 있다.
        return (
            (self.date_from is None or tx.date >= self.date_from)
            and (self.date_to is None or tx.date <= self.date_to)
            and (self.month is None or tx.date[:7] == self.month)
            and (self.category is None or tx.category == self.category)
            and (self.type is None or tx.type == self.type)
            and (self.query is None or self.query.lower() in tx.memo.lower())
            and (self.tag is None or self.tag in tx.tags)
        )


@dataclass(frozen=True)
class MonthlySummary:
    month: str
    count: int
    income: int
    expense: int
    top_expenses: list[tuple[str, int]]
    budget: int | None

    @property
    def balance(self) -> int:
        return self.income - self.expense
