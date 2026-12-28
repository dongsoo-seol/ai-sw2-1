"""여러 기능에 공통인 관심사(예외 처리, 로그·시간 측정)를 분리한 데코레이터."""
from __future__ import annotations

import errno
import functools
import logging
import os
import sys
import time
from typing import Callable, ParamSpec, TypeVar

from .errors import AppError

P = ParamSpec("P")
R = TypeVar("R")
logger = logging.getLogger("budget_app")


def report_error(message: str, hint: str) -> None:
    print(f"[오류] {message}", file=sys.stderr)
    if hint:
        print(f"[힌트] {hint}", file=sys.stderr)


def is_closed_pipe(error: OSError) -> bool:
    """`| head`처럼 받는 쪽이 먼저 끝난 경우. Windows는 EINVAL로 알린다."""
    return error.filename is None and error.errno in (errno.EPIPE, errno.EINVAL)


def handle_errors(func: Callable[P, int]) -> Callable[P, int]:
    """예외를 '원인 + 힌트' 출력과 0이 아닌 종료 코드로 바꾼다."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> int:
        try:
            return func(*args, **kwargs)
        except AppError as error:
            report_error(error.message, error.hint)
            return error.exit_code
        except (KeyboardInterrupt, EOFError):
            print(file=sys.stderr)
            report_error("입력이 중단되어 저장하지 않았습니다.", "명령을 다시 실행하세요.")
            return 130
        except OSError as error:
            if is_closed_pipe(error):
                # 종료할 때 남은 출력을 다시 쓰다가 오류가 나지 않게 버린다.
                os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
                return 0
            report_error(
                f"파일을 처리하지 못했습니다: {error}",
                "경로, 쓰기 권한, 다른 프로그램의 파일 사용 여부를 확인하세요.",
            )
            return 1
        except Exception as error:  # 마지막 안전망: 스택트레이스를 노출하지 않는다.
            report_error(
                f"예상하지 못한 문제입니다: {type(error).__name__}: {error}",
                "입력값과 저장 파일을 확인한 뒤 다시 실행하세요.",
            )
            return 1

    return wrapper


def log_execution(func: Callable[P, R]) -> Callable[P, R]:
    """실행 결과와 걸린 시간을 로그로 남긴다(--verbose일 때 보인다)."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        started = time.perf_counter()
        outcome = "실패"
        try:
            result = func(*args, **kwargs)
            outcome = "완료"
            return result
        finally:
            elapsed = (time.perf_counter() - started) * 1000
            logger.info("%s %s (%.1fms)", func.__name__, outcome, elapsed)

    return wrapper
