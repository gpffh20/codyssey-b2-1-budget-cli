from __future__ import annotations

from argparse import Namespace
from collections.abc import Callable
from functools import wraps
import csv
import logging
import sys
from time import perf_counter
from typing import ParamSpec, TypeVar

from budget_app.models import BudgetError


P = ParamSpec("P")
R = TypeVar("R")
logger = logging.getLogger("budget_app")


def log_command(function: Callable[[Namespace], int]) -> Callable[[Namespace], int]:
    """Record the command and exit code without logging transaction data."""

    @wraps(function)
    def wrapper(args: Namespace) -> int:
        logger.info("command=%s start", args.command)
        code = function(args)
        logger.info("command=%s exit=%d", args.command, code)
        return code

    return wrapper


def timed(function: Callable[P, R]) -> Callable[P, R]:
    """Measure elapsed wall time, including exceptional exits."""

    @wraps(function)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        start = perf_counter()
        try:
            return function(*args, **kwargs)
        finally:
            logger.info("%s elapsed_ms=%.2f", function.__name__, (perf_counter() - start) * 1000)

    return wrapper


def cli_guard(function: Callable[P, int]) -> Callable[P, int]:
    """Convert expected application errors into concise CLI messages."""

    @wraps(function)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> int:
        try:
            return function(*args, **kwargs)
        except BudgetError as error:
            print(f"[오류] {error}", file=sys.stderr)
            print(f"[힌트] {error.hint}", file=sys.stderr)
            return 2
        except (EOFError, KeyboardInterrupt):
            print("[오류] 입력이 중단되었습니다.\n[힌트] 명령을 다시 실행하세요.", file=sys.stderr)
            return 2
        except (KeyError, TypeError) as error:
            print(f"[오류] 저장 레코드 형식 오류: {error}", file=sys.stderr)
            print("[힌트] JSONL 파일의 필드 이름과 값 형식을 확인하세요.", file=sys.stderr)
            return 2
        except (OSError, ValueError, csv.Error) as error:
            print(f"[오류] 작업을 완료하지 못했습니다: {error}", file=sys.stderr)
            print("[힌트] 입력값과 파일 접근 권한을 확인하세요.", file=sys.stderr)
            return 2

    return wrapper
