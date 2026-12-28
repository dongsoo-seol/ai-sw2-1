"""명령줄 계층: 옵션 해석, 대화형 입력, 결과 출력을 담당한다."""
from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import NoReturn, TypeVar

from . import formatter
from .decorators import handle_errors, log_execution, report_error
from .errors import UsageError, ValidationError
from .models import (
    Budget,
    SearchFilter,
    parse_category,
    parse_date,
    parse_day,
    parse_memo,
    parse_month,
    parse_positive_int,
    parse_tags,
    parse_type,
)
from .service import BudgetService
from .storage import DataStore

T = TypeVar("T")


class Parser(argparse.ArgumentParser):
    """옵션 오류도 다른 오류와 같은 '원인 + 힌트' 형식으로 바꾼다."""

    def error(self, message: str) -> NoReturn:
        raise UsageError(
            f"명령 사용법이 올바르지 않습니다: {message}", f"도움말: {self.prog} --help"
        )


def option(parser: Callable[[str], T]) -> Callable[[str], T]:
    """검증 함수를 argparse의 type으로 쓸 수 있게 감싼다."""

    def convert(text: str) -> T:
        try:
            return parser(text)
        except ValidationError as error:
            raise argparse.ArgumentTypeError(f"{error.message} {error.hint}") from None

    return convert


def count_option(text: str) -> int:
    return parse_positive_int(text, "개수")


def ask(prompt: str, parser: Callable[[str], T]) -> T:
    """올바른 값이 들어올 때까지 다시 묻는다."""
    while True:
        try:
            return parser(input(prompt))
        except ValidationError as error:
            report_error(error.message, error.hint)


def print_lines(lines: Iterable[str], empty: str) -> None:
    printed = False
    for line in lines:
        print(line)
        printed = True
    if not printed:
        print(empty)


# ---- 명령 처리 함수 ----
def ask_entry(service: BudgetService) -> dict[str, object]:
    """add와 recurring add가 함께 쓰는 입력 항목."""

    def registered(text: str) -> str:
        return service.require_category(parse_category(text))

    print(f"등록된 카테고리: {', '.join(service.category_names())}")
    return {
        "type": ask("타입(income/expense): ", parse_type),
        "category": ask("카테고리: ", registered),
        "amount": ask("금액(양수): ", parse_positive_int),
        "memo": ask("메모(선택): ", parse_memo),
        "tags": ask("태그(쉼표로 구분, 없으면 엔터): ", parse_tags),
    }


def run_add(service: BudgetService, args: argparse.Namespace) -> None:
    day = ask("날짜(YYYY-MM-DD): ", parse_date)
    tx = service.add_transaction(date=day, **ask_entry(service))
    print(f"[저장 완료] id={tx.id}")


def make_filter(args: argparse.Namespace) -> SearchFilter:
    names = ("date_from", "date_to", "month", "category", "type", "query", "tag")
    return SearchFilter(**{name: getattr(args, name, None) for name in names})


def run_list(service: BudgetService, args: argparse.Namespace) -> None:
    rows = service.search(SearchFilter(), args.limit)
    print_lines(formatter.transaction_table(rows), "데이터 없음")


def run_search(service: BudgetService, args: argparse.Namespace) -> None:
    rows = service.search(make_filter(args), args.limit)
    print_lines(formatter.transaction_table(rows), "조건에 맞는 데이터 없음")


def run_summary(service: BudgetService, args: argparse.Namespace) -> None:
    print_lines(formatter.summary_lines(service.summarize(args.month, args.top)), "")


def run_update(service: BudgetService, args: argparse.Namespace) -> None:
    names = ("date", "type", "category", "amount", "memo", "tags")
    changes = {n: getattr(args, n) for n in names if getattr(args, n) is not None}
    if not changes:
        raise UsageError(
            "수정할 항목이 없습니다.",
            "--date, --type, --category, --amount, --memo, --tags 중 하나 이상을 지정하세요.",
        )
    tx = service.update_transaction(args.id, changes)
    print(f"[수정 완료] id={tx.id}")


def run_delete(service: BudgetService, args: argparse.Namespace) -> None:
    service.delete_transaction(args.id)
    print(f"[삭제 완료] id={args.id}")


def run_budget_set(service: BudgetService, args: argparse.Namespace) -> None:
    budget = Budget(args.month, args.amount)
    service.set_budget(budget)
    print(f"[저장 완료] {formatter.budget_line(budget)}")


def run_budget_list(service: BudgetService, args: argparse.Namespace) -> None:
    lines = map(formatter.budget_line, service.budgets(args.month))
    print_lines(lines, "설정된 예산 없음")


def run_category_add(service: BudgetService, args: argparse.Namespace) -> None:
    name = args.name or ask("카테고리명: ", parse_category)
    service.add_category(name)
    print(f"[저장 완료] category={name}")


def run_category_list(service: BudgetService, args: argparse.Namespace) -> None:
    print_lines((f"- {name}" for name in service.category_names()), "카테고리 없음")


def run_category_remove(service: BudgetService, args: argparse.Namespace) -> None:
    name = args.name or ask("삭제할 카테고리명: ", parse_category)
    moved = service.remove_category(name, args.replace_with)
    detail = f" ({moved}건을 {args.replace_with}(으)로 변경)" if moved else ""
    print(f"[삭제 완료] category={name}{detail}")


def run_import(service: BudgetService, args: argparse.Namespace) -> None:
    result = service.import_csv(args.source)
    print(f"[완료] imported={result.imported}, skipped={len(result.skipped)}")
    for reason in result.skipped:
        print(f"  - {reason}", file=sys.stderr)


def run_export(service: BudgetService, args: argparse.Namespace) -> None:
    if not (args.month or args.date_from or args.date_to):
        raise UsageError(
            "내보낼 기간이 필요합니다.",
            "--month YYYY-MM 또는 --from YYYY-MM-DD --to YYYY-MM-DD를 지정하세요.",
        )
    count = service.export_csv(args.out, make_filter(args))
    print(f"[완료] {args.out} ({count} records)")


def run_backup(service: BudgetService, args: argparse.Namespace) -> None:
    print(f"[백업 완료] {service.backup()}")


def run_recurring_add(service: BudgetService, args: argparse.Namespace) -> None:
    day = ask("매월 날짜(1~31): ", parse_day)
    rule = service.add_recurring(day=day, **ask_entry(service))
    print(f"[저장 완료] id={rule.id}")


def run_recurring_list(service: BudgetService, args: argparse.Namespace) -> None:
    print_lines(formatter.recurring_table(service.recurring_rules()), "반복 내역 없음")


def run_recurring_remove(service: BudgetService, args: argparse.Namespace) -> None:
    service.remove_recurring(args.id)
    print(f"[삭제 완료] id={args.id}")


def run_recurring_apply(service: BudgetService, args: argparse.Namespace) -> None:
    created, skipped = service.apply_recurring(args.month)
    print(f"[완료] {args.month} created={created}, skipped={skipped}")


# ---- 옵션 정의 ----
def build_parser() -> Parser:
    # SUPPRESS: 하위 명령의 기본값이 앞에서 지정한 값을 덮어쓰지 않게 한다.
    common = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    common.add_argument("--data-dir", type=Path, help="저장 폴더 (기본값: ./data)")
    common.add_argument("--verbose", action="store_true", help="실행 로그와 시간 출력")

    root = Parser(
        prog="python -m budget_app",
        description="파일 기반 콘솔 용돈 기입장",
        parents=[common],
        allow_abbrev=False,
    )

    def group(parent: argparse.ArgumentParser) -> Callable[..., argparse.ArgumentParser]:
        commands = parent.add_subparsers(
            title="명령", metavar="<command>", required=True, parser_class=Parser
        )

        def command(
            name: str, text: str, run: Callable[..., None] | None = None
        ) -> argparse.ArgumentParser:
            parser = commands.add_parser(
                name, help=text, description=text, parents=[common], allow_abbrev=False
            )
            if run:
                parser.set_defaults(run=run)
            return parser

        return command

    def add_period(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--from", dest="date_from", type=option(parse_date),
                            metavar="YYYY-MM-DD", help="시작일(포함)")
        parser.add_argument("--to", dest="date_to", type=option(parse_date),
                            metavar="YYYY-MM-DD", help="종료일(포함)")

    def add_month(parser: argparse.ArgumentParser, required: bool = True) -> None:
        parser.add_argument("--month", type=option(parse_month), required=required,
                            metavar="YYYY-MM", help="대상 월")

    command = group(root)
    command("add", "거래 추가 (대화형)", run_add)

    p = command("list", "거래 목록 (최신순)", run_list)
    p.add_argument("--limit", type=option(count_option), default=10, metavar="N",
                   help="출력 개수 (기본값: 10)")

    p = command("search", "거래 검색 (최신순)", run_search)
    add_period(p)
    p.add_argument("--category", help="카테고리")
    p.add_argument("--type", type=option(parse_type), help="income 또는 expense")
    p.add_argument("--q", dest="query", metavar="키워드", help="메모에 포함된 글자")
    p.add_argument("--tag", help="태그 (정확히 일치)")
    p.add_argument("--limit", type=option(count_option), metavar="N",
                   help="출력 개수 (기본값: 전체)")

    p = command("summary", "월별 요약", run_summary)
    add_month(p)
    p.add_argument("--top", type=option(count_option), default=5, metavar="N",
                   help="지출 상위 카테고리 수 (기본값: 5)")

    p = command("update", "거래 수정 (옵션 방식)", run_update)
    p.add_argument("--id", required=True, help="거래 id")
    p.add_argument("--date", type=option(parse_date), metavar="YYYY-MM-DD")
    p.add_argument("--type", type=option(parse_type), help="income 또는 expense")
    p.add_argument("--category", type=option(parse_category))
    p.add_argument("--amount", type=option(parse_positive_int))
    p.add_argument("--memo", type=parse_memo, help="--memo= 로 쓰면 비움")
    p.add_argument("--tags", type=parse_tags, help="쉼표로 구분, --tags= 로 쓰면 비움")

    p = command("delete", "거래 삭제", run_delete)
    p.add_argument("--id", required=True, help="거래 id")

    budget = group(command("budget", "월 예산 관리"))
    p = budget("set", "월 예산 저장", run_budget_set)
    add_month(p)
    p.add_argument("--amount", type=option(parse_positive_int), required=True)
    add_month(budget("list", "월 예산 조회", run_budget_list), required=False)

    category = group(command("category", "카테고리 관리"))
    p = category("add", "카테고리 추가", run_category_add)
    p.add_argument("--name", type=option(parse_category), help="생략하면 대화형 입력")
    category("list", "카테고리 목록", run_category_list)
    p = category("remove", "카테고리 삭제", run_category_remove)
    p.add_argument("--name", type=option(parse_category), help="생략하면 대화형 입력")
    p.add_argument("--replace-with", type=option(parse_category), metavar="카테고리",
                   help="사용 중인 내역을 옮길 카테고리")

    p = command("import", "CSV 가져오기", run_import)
    p.add_argument("--from", dest="source", type=Path, required=True, metavar="CSV")

    p = command("export", "CSV 내보내기", run_export)
    p.add_argument("--out", type=Path, required=True, metavar="CSV")
    add_month(p, required=False)
    add_period(p)

    command("backup", "전체 데이터 백업", run_backup)

    recurring = group(command("recurring", "반복 내역 관리"))
    recurring("add", "반복 내역 등록 (대화형)", run_recurring_add)
    recurring("list", "반복 내역 목록", run_recurring_list)
    p = recurring("remove", "반복 내역 삭제", run_recurring_remove)
    p.add_argument("--id", required=True, help="반복 내역 id")
    add_month(recurring("apply", "해당 월의 거래 자동 생성", run_recurring_apply))
    return root


@handle_errors
def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # 콘솔이 표현하지 못하는 글자(예: cp949의 이모지) 때문에 멈추지 않게 한다.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as finished:  # --help를 출력하고 정상 종료할 때
        return int(finished.code or 0)
    logging.basicConfig(
        level=logging.INFO if getattr(args, "verbose", False) else logging.WARNING,
        format="[로그] %(message)s",
        force=True,
    )
    directory = getattr(args, "data_dir", Path("data"))
    service = BudgetService(DataStore(directory))
    if service.initialize():
        print(f"[안내] 저장 폴더를 준비했습니다: {directory}", file=sys.stderr)
    log_execution(args.run)(service, args)
    sys.stdout.flush()  # 출력 오류도 handle_errors 안에서 처리되게 한다.
    return 0
