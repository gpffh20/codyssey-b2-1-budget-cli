# 제출 Runbook

```bash
python3 -m unittest discover -s tests -v
python3 -m budget_app --data-dir demo-data category list
python3 -m budget_app --data-dir demo-data add
python3 -m budget_app --data-dir demo-data list --limit 3
python3 -m budget_app --data-dir demo-data summary --month 2026-09 --top 3
```

저장소 루트에서 실행한다. 요구사항별 검증표와 실제 요약 출력은 README에 있다. `demo-data/`가 필요 없으면 삭제해도 되며 기본 `data/`는 실행 시 자동 생성된다.
