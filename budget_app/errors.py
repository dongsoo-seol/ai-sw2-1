"""사용자에게 '원인 + 해결 힌트'로 보여 줄 오류."""


class AppError(Exception):
    """예상 가능한 오류. exit_code는 프로그램 종료 코드로 쓴다."""

    exit_code = 1

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class ValidationError(AppError):
    """입력값이 규칙에 맞지 않음."""


class NotFoundError(AppError):
    """요청한 데이터가 없음."""


class StorageError(AppError):
    """저장 파일을 읽거나 쓸 수 없음."""


class UsageError(AppError):
    """명령어나 옵션을 잘못 사용함."""

    exit_code = 2
