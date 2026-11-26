from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import NoReturn

from budget_app.decorators import cli_guard, log_command, timed
from budget_app.models import Transaction
from budget_app.services import BudgetService


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, f"[오류] {message}\n[힌트] {self.prog} --help로 옵션을 확인하세요.\n")


def build_parser() -> argparse.ArgumentParser:
    parser = ArgumentParser(prog="python -m budget_app", description="JSONL 기반 용돈기입장")
    parser.add_argument("--data-dir", default="data", help="저장 폴더 (기본: ./data)")
    parser.add_argument("--verbose", action="store_true", help="실행 로그와 소요 시간을 표준 오류에 표시")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("add", help="대화형으로 거래 추가")

    list_parser = commands.add_parser("list", help="최신순 거래 목록")
    list_parser.add_argument("--limit", type=int, default=20)

    search = commands.add_parser("search", help="조건으로 거래 검색")
    search.add_argument("--from", dest="date_from")
    search.add_argument("--to", dest="date_to")
    search.add_argument("--category")
    search.add_argument("--type", choices=("income", "expense"))
    search.add_argument("--q")
    search.add_argument("--tag")

    summary = commands.add_parser("summary", help="월별 요약")
    summary.add_argument("--month", required=True)
    summary.add_argument("--top", type=int, default=3)

    budget = commands.add_parser("budget", help="월 예산 관리")
    budget_commands = budget.add_subparsers(dest="budget_command", required=True)
    budget_set = budget_commands.add_parser("set")
    budget_set.add_argument("--month", required=True)
    budget_set.add_argument("--amount", type=int, required=True)
    budget_show = budget_commands.add_parser("show")
    budget_show.add_argument("--month")

    category = commands.add_parser("category", help="카테고리 관리")
    category_commands = category.add_subparsers(dest="category_command", required=True)
    category_add = category_commands.add_parser("add")
    category_add.add_argument("--name")
    category_commands.add_parser("list")
    category_remove = category_commands.add_parser("remove")
    category_remove.add_argument("--name", required=True)

    update = commands.add_parser("update", help="옵션 기반 거래 수정")
    update.add_argument("--id", required=True)
    update.add_argument("--date")
    update.add_argument("--type", choices=("income", "expense"))
    update.add_argument("--category")
    update.add_argument("--amount", type=int)
    update.add_argument("--memo")
    update.add_argument("--tags")

    delete = commands.add_parser("delete", help="거래 삭제")
    delete.add_argument("--id", required=True)

    import_parser = commands.add_parser("import", help="CSV 가져오기")
    import_parser.add_argument("--from", dest="source", type=Path, required=True)

    export = commands.add_parser("export", help="CSV 내보내기")
    export.add_argument("--out", type=Path, required=True)
    export.add_argument("--month")
    export.add_argument("--from", dest="date_from")
    export.add_argument("--to", dest="date_to")
    return parser


def print_transaction(item: Transaction) -> None:
    tags = f" [{', '.join(item.tags)}]" if item.tags else ""
    memo = item.memo or "-"
    print(f"{item.id} | {item.date} | {item.type:7} | {item.category:12} | {item.amount:>10,}원 | {memo}{tags}")


@log_command
@timed
@cli_guard
def run(args: argparse.Namespace) -> int:
    service = BudgetService(Path(args.data_dir))

    if args.command == "add":
        item = service.add_transaction(
            date_value=service.validate_date(input("날짜 (YYYY-MM-DD): ").strip()),
            transaction_type=service.validate_type(input("타입 (income/expense): ").strip()),
            category=service.validate_category(input("카테고리: ").strip()),
            amount=service.validate_amount(input("금액 (양수): ").strip()),
            memo=input("메모 (선택): ").strip(),
            tags=input("태그 (쉼표 구분, 선택): ").strip(),
        )
        print(f"[저장 완료] id={item.id}")
    elif args.command == "list":
        for item in service.search(limit=args.limit):
            print_transaction(item)
    elif args.command == "search":
        for item in service.search(
            date_from=args.date_from,
            date_to=args.date_to,
            category=args.category,
            transaction_type=args.type,
            query=args.q,
            tag=args.tag,
        ):
            print_transaction(item)
    elif args.command == "summary":
        result = service.summary(args.month, args.top)
        if result["count"] == 0:
            print("데이터 없음")
        print(f"총 수입: {result['income']:,}원")
        print(f"총 지출: {result['expense']:,}원")
        print(f"잔액: {result['balance']:,}원")
        if result["budget"] is not None:
            print(f"예산: {result['budget']:,}원 (사용률 {result['usage']:.1f}%)")
            if result["expense"] > result["budget"]:
                print("[WARNING] 월 예산을 초과했습니다.")
        print(f"지출 TOP {args.top}")
        for index, (category, amount) in enumerate(result["top"], 1):
            print(f"{index}) {category} {amount:,}원")
    elif args.command == "budget":
        if args.budget_command == "set":
            month = service.validate_month(args.month)
            amount = service.validate_amount(args.amount)
            service.budgets.set(month, amount)
            print(f"[저장 완료] {month} 예산 {amount:,}원")
        elif args.month:
            month = service.validate_month(args.month)
            amount = service.budgets.get(month)
            print(f"{month}: {amount:,}원" if amount is not None else "설정된 예산이 없습니다.")
        else:
            for month, amount in service.budgets.list():
                print(f"{month}: {amount:,}원")
    elif args.command == "category":
        if args.category_command == "list":
            for name in service.categories.list():
                print(f"- {name}")
        elif args.category_command == "add":
            name = (args.name or input("카테고리명: ")).strip()
            if not name:
                raise ValueError("카테고리명은 비어 있을 수 없습니다.")
            created = service.categories.add_category(name)
            print(f"[저장 완료] category={name}" if created else "이미 존재하는 카테고리입니다.")
        else:
            service.remove_category(args.name)
            print(f"[삭제 완료] category={args.name}")
    elif args.command == "update":
        changes = {
            "date": args.date,
            "type": args.type,
            "category": args.category,
            "amount": args.amount,
            "memo": args.memo,
            "tags": args.tags,
        }
        item = service.update_transaction(args.id, changes)
        print(f"[수정 완료] id={item.id}")
    elif args.command == "delete":
        service.delete_transaction(args.id)
        print(f"[삭제 완료] id={args.id}")
    elif args.command == "import":
        def report_skip(line: int, reason: str) -> None:
            print(f"[건너뜀] CSV {line}행: {reason}", file=sys.stderr)

        imported, skipped = service.import_csv(args.source, on_skip=report_skip)
        print(f"[완료] imported={imported}, skipped={skipped}")
    elif args.command == "export":
        count = service.export_csv(
            args.out, month=args.month, date_from=args.date_from, date_to=args.date_to
        )
        print(f"[완료] {args.out} ({count} records)")
    return 0


def main() -> int:
    args = build_parser().parse_args()
    if args.verbose:
        logging.basicConfig(level=logging.INFO, format="%(message)s")
    return run(args)
