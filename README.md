# JSONL 용돈기입장 CLI

Python 표준 라이브러리만 사용한 파일 기반 용돈기입장이다. 거래 CRUD, 조건 검색, 월별 요약, 예산 경고, 카테고리 관리, CSV 가져오기·내보내기를 제공한다.

## 설계

- `models.py`: `Transaction` 데이터 모델과 사용자 오류
- `storage.py`: 세 JSONL 저장소, 줄 단위 읽기, 임시 파일 기반 원자적 교체
- `services.py`: 입력 검증과 가계부 규칙
- `cli.py`: `argparse` 명령과 출력
- `decorators.py`: 예외를 원인·힌트·종료 코드로 바꾸는 `cli_guard`

데이터는 기본적으로 `data/transactions.jsonl`, `data/categories.jsonl`, `data/budgets.jsonl`에 분리 저장된다. `--data-dir`을 명령 앞에 지정하면 다른 폴더를 사용할 수 있다.

## 실행

Python 3.10 이상에서 저장소 루트로 이동한 뒤 실행한다. 패키지 설치는 필요 없다. 최초 실행 시 저장 파일과 기본 카테고리를 만든다.

```bash
python3 -m budget_app --help
python3 -m budget_app add
python3 -m budget_app list --limit 10
python3 -m budget_app search --from 2026-09-01 --to 2026-09-30 --category food
python3 -m budget_app summary --month 2026-09 --top 3
python3 -m budget_app budget set --month 2026-09 --amount 500000
python3 -m budget_app budget show --month 2026-09
python3 -m budget_app category add --name books
python3 -m budget_app category list
python3 -m budget_app category remove --name books
python3 -m budget_app update --id TX-000001 --amount 18000
python3 -m budget_app delete --id TX-000001
```

`update`는 옵션 방식으로 고정했다. 전달하지 않은 필드는 기존 값을 유지한다.

## CSV 스키마

UTF-8, 헤더 포함 CSV를 사용한다.

| 열 | 필수 | 내용 |
|---|---:|---|
| `date` | Y | `YYYY-MM-DD` |
| `type` | Y | `income` 또는 `expense` |
| `category` | Y | 등록된 카테고리 |
| `amount` | Y | 양의 정수 |
| `memo` | N | 메모 |
| `tags` | N | 쉼표 구분 태그 |

```bash
python3 -m budget_app export --out exports/2026-09.csv --month 2026-09
python3 -m budget_app export --out exports/week.csv --from 2026-09-01 --to 2026-09-07
python3 -m budget_app --data-dir imported-data import --from exports/2026-09.csv
```

내보내기에는 월 또는 시작일과 종료일 한 쌍이 필요하다. 두 조건을 함께 주면 겹치는 기간을 내보낸다. 가져올 때는 대상 저장소에 카테고리가 등록돼 있어야 한다. 선택 열과 행 끝의 선택값은 생략할 수 있다. 필수값 오류는 해당 행을 건너뛰고 건수에 반영한다. 파일 자체를 읽을 수 없거나 CSV 구문이 깨지면 기존 거래 파일을 보존한다.

## 검증

```bash
python3 -m unittest discover -s tests -v
```

테스트는 임시 폴더를 사용한다. 기능 번호는 PDF의 ‘4. 기능 요구 사항’, 결과물 번호는 ‘2. 최종 결과물’을 따른다. CLI 테스트는 명령마다 새 Python 프로세스를 실행해 이전 명령에서 저장한 데이터도 검증한다.

| 기능 | 결과물 | 검증한 세부 조건 |
|---|---|---|
| 1. 실행과 입력 | 1–9 공통 | 모듈 실행, 전체 명령과 하위 명령의 `--help`, 대화형 추가, 긴 옵션, 옵션 기반 수정, 오류 종료 코드와 힌트 |
| 2. 거래 모델 | 1, 7 | 데이터클래스의 7개 필드, 서로 다른 ID, 선택 필드 생략, 실제 달력 날짜, 양의 정수, 허용 타입과 등록 카테고리 |
| 3. 저장 | 10 | 기본·사용자 지정 폴더, 세 JSONL 자동 생성, 빈 카테고리 파일의 기본값 복원, 재실행 후 거래·예산·카테고리 유지 |
| 4. 추가 | 1 | 순차 입력, 저장 메시지와 ID, 잘못된 필드 안내, 미등록 카테고리 등록 안내, 입력 중단 시 거래 보존 |
| 5. 목록 | 2 | 거래일 내림차순, 같은 날의 ID 내림차순, 기본 20건, 지정 개수, 531건을 이용한 페이지 경계 검증 |
| 6. 수정·삭제 | 7, 8 | ID로 지정, 모든 수정 옵션, 생략한 필드 보존, 없는 ID 안내, 파일 교체 실패 시 원본 보존 |
| 7. 검색 | 3 | 시작일·종료일 경계 포함, 카테고리·타입·메모·태그 각각과 조합, 여러 페이지의 최신순 결과 |
| 8. 월별 요약 | 4 | 다른 달 제외, 수입·지출·잔액, 같은 카테고리 합산, TOP N 순위와 건수, 빈 달 안내 |
| 9. 예산 | 5 | 월별 설정·변경·조회, 미달·정확히 소진·초과 시 사용률과 경고, 거래가 없는 달의 0% |
| 10. 카테고리 | 6 | 대화형 추가, 목록, 미사용 항목 삭제, 사용 중인 항목 삭제 차단 및 보존 |
| 11. 가져오기·내보내기 | 9 | 필수 헤더, 선택 열 생략, UTF-8 한글·쉼표·태그 왕복, 처리 건수, 월·기간 필터, 부분 기간 거부, 실패 시 기존 파일 보존 |

결과물 10의 문서 요건은 위 실행 예시, 저장 경로와 형식, CSV 스키마에서 확인할 수 있다. 모델·저장소·서비스·CLI를 모듈로 분리했고, CLI에는 공통 오류 처리 데코레이터를 적용했다.

## 실행 결과

수입 50,000원과 식비 지출 12,000원을 입력하고 월 예산을 10,000원으로 설정한 뒤 `summary --month 2026-09 --top 1`을 실행한 결과다.

```text
총 수입: 50,000원
총 지출: 12,000원
잔액: 38,000원
예산: 10,000원 (사용률 120.0%)
[WARNING] 월 예산을 초과했습니다.
지출 TOP 1
1) food 12,000원
```

## 정렬과 파일 처리

목록과 검색은 거래일이 가장 최근인 항목부터 출력한다. 같은 날에는 거래 ID가 큰 항목이 먼저 나온다. 과거 거래를 나중에 입력하거나 날짜를 수정해도 같은 기준을 적용한다.

거래 파일은 제너레이터로 한 줄씩 읽는다. 정렬된 결과 한 페이지에 최대 256건만 모으고, 다음 페이지가 필요하면 직전 페이지 마지막 거래보다 앞선 거래를 다시 검색한다. 기본 목록은 파일을 한 번 훑으며 상위 20건을 고른다. 전체 조회는 메모리를 제한하는 대신 페이지마다 파일을 다시 읽는다.

수정·삭제와 CSV 입출력은 같은 폴더의 임시 파일에 결과를 완성한 뒤 원자적으로 교체한다.
