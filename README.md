# 나만의 용돈 기입장 (budget_app)

코디세이 AI/SW 도구학습 2-1 과제입니다. 수입과 지출을 파일에 저장하고 검색·요약하는 콘솔 프로그램으로, Python 표준 라이브러리만 사용합니다.

## 실행 방법

Python 3.10 이상이 필요합니다. 별도 설치 없이 이 폴더에서 실행합니다.

```powershell
python -m budget_app --help
python -m budget_app add
python -m unittest discover -s tests -t .
```

- 모든 명령에서 `--help`로 사용법을 볼 수 있습니다.
- `--data-dir <폴더>`로 저장 폴더를, `--verbose`로 실행 로그와 걸린 시간을 볼 수 있습니다.
- 정상 종료 코드는 0입니다. 일반 오류는 1, 명령 사용법 오류는 2, 입력 중단은 130입니다.

## 주요 명령

| 기능 | 예시 (`python -m budget_app` 뒤에 입력) |
|---|---|
| 추가 (대화형) | `add` |
| 목록 (최신순, 기본 10건) | `list --limit 3` |
| 검색 | `search --from 2024-01-01 --to 2024-01-31 --category food --type expense --q 점심 --tag meal` |
| 월별 요약 | `summary --month 2024-01 --top 3` |
| 예산 설정·조회 | `budget set --month 2024-01 --amount 500000`, `budget list` |
| 카테고리 | `category add`, `category list`, `category remove --name food --replace-with etc` |
| 수정 (**옵션 방식으로 고정**) | `update --id TX-000001 --amount 9000 --memo 저녁` |
| 삭제 | `delete --id TX-000001` |
| CSV 가져오기 | `import --from examples/import.csv` |
| CSV 내보내기 | `export --out export.csv --month 2024-01` |
| 백업 (보너스) | `backup` |
| 반복 내역 (보너스) | `recurring add`, `recurring list`, `recurring apply --month 2024-02`, `recurring remove --id RC-000001` |

목록에서 너비를 넘는 카테고리와 메모는 `…`로 줄여 보여 줍니다. 저장된 값은 그대로이며 `export`로 전체를 볼 수 있습니다.

`update`는 지정한 항목만 바꿉니다. `--memo=`와 `--tags=`처럼 값 없이 쓰면 내용을 비웁니다.

### 실행 예시

```text
$ python -m budget_app import --from examples/import.csv
[완료] imported=5, skipped=0

$ python -m budget_app list --limit 3
ID        | 날짜       | 타입    | 카테고리     |                금액 | 메모                           | 태그
----------+------------+---------+--------------+---------------------+--------------------------------+-----
TX-000005 | 2024-01-21 | expense | food         |              30,000 | 장보기                         | meal
TX-000004 | 2024-01-20 | expense | rent         |             150,000 | 월세                           | home
TX-000003 | 2024-01-15 | expense | food         |              15,000 | 점심                           | meal,friend

$ python -m budget_app budget set --month 2024-01 --amount 200000
[저장 완료] 2024-01 예산 200,000원

$ python -m budget_app summary --month 2024-01 --top 3
[2024-01 요약]
총 수입: 3,000,000원
총 지출: 215,000원
잔액: 2,785,000원
예산: 200,000원 (사용률 107.5%)
[경고] 예산을 15,000원 초과했습니다.

지출 TOP 3
1) rent 150,000원
2) food 45,000원
3) transport 20,000원
```

## 저장 파일

기본 위치는 실행한 폴더의 `data/`이고, 형식은 한 줄에 데이터 하나를 담는 JSONL(UTF-8)입니다. 파일이 없으면 자동으로 만듭니다.

| 파일 | 내용 | 예 |
|---|---|---|
| `transactions.jsonl` | 거래 | `{"id": "TX-000003", "type": "expense", "date": "2024-01-15", "amount": 15000, "category": "food", "memo": "점심", "tags": ["meal", "friend"], "source": ""}` |
| `categories.jsonl` | 카테고리 | `{"name": "food"}` |
| `budgets.jsonl` | 월 예산 | `{"month": "2024-01", "amount": 200000}` |
| `recurring.jsonl` | 반복 내역 규칙 | `{"id": "RC-000001", "type": "expense", "day": 31, "amount": 500000, "category": "rent", "memo": "월세", "tags": []}` |
| `counters.jsonl` | 마지막 발급 번호 | `{"name": "TX", "last": 5}` |

- 카테고리 파일이 비어 있으면 `food, transport, rent, salary, etc`를 자동으로 만듭니다.
- 사용 중인 카테고리는 `--replace-with`로 대체 카테고리를 지정해야 삭제됩니다.
- 마지막 남은 카테고리는 삭제할 수 없습니다.
- 삭제한 거래의 id는 다시 쓰지 않습니다.
- `backup`은 위 5개 파일을 `data/backups/backup-날짜-시각.zip`으로 묶습니다. 복구하려면 압축을 풀어 `data/`에 덮어씁니다.

## CSV 스키마

UTF-8이며 첫 줄에 헤더가 있어야 합니다. import와 export가 같은 형식을 씁니다.

| column | required | 설명 |
|---|---|---|
| date | Y | YYYY-MM-DD |
| type | Y | income / expense |
| category | Y | 등록된 카테고리 |
| amount | Y | 양수 정수 |
| memo | N | 문자열 |
| tags | N | 쉼표(,) 구분 문자열 |

- import는 잘못된 행을 이유와 함께 건너뛰고 올바른 행만 저장합니다. 따옴표가 깨진 CSV는 행 경계를 믿을 수 없어 줄 번호를 알리고 아무것도 저장하지 않습니다. 같은 파일을 두 번 가져오면 거래도 두 번 등록됩니다.
- export는 `--month`, `--from`, `--to` 중 하나 이상이 필요하며, 같은 이름의 CSV가 있으면 덮어씁니다.

## 구조

| 모듈 | 책임 |
|---|---|
| `cli.py` | 옵션 해석, 대화형 입력, 결과 출력 |
| `service.py` | 업무 규칙 (카테고리 확인, 요약 계산, CSV, 반복 내역) |
| `storage.py` | JSONL 읽기·쓰기, 원자적 교체, 최신순 정렬 |
| `models.py` | dataclass와 입력 검증 |
| `formatter.py` | 표와 요약 문구 |
| `decorators.py`, `errors.py` | 공통 예외 처리, 로그·시간 측정, 오류 종류 |

### 설계 이유

- **제너레이터**: `JsonlStore.stream()`은 `yield`로 한 줄씩 넘깁니다. `list`는 `heapq.nlargest`로 필요한 N건만 기억하고, 전체 검색은 10,000건씩 정렬한 임시 파일을 합칩니다(외부 정렬). 그래서 거래 전체를 메모리에 올리지 않고도 최신순으로 출력합니다.
- **데코레이터**: `@handle_errors`는 모든 오류를 원인·힌트·종료 코드로 바꾸고, `@log_execution`은 실행 시간을 기록합니다(`--verbose`로 출력). 각 기능 함수에는 업무 코드만 남습니다.
- **타입 힌트**: 예를 들어 `find(...) -> Transaction | None`은 거래가 없을 수 있음을 알려 주므로, 호출하는 쪽에서 `None`을 처리해야 한다는 점이 드러납니다.
- **원자적 교체**: 수정·삭제는 임시 파일에 모두 쓴 뒤 `os.replace`로 바꿉니다. 도중에 실패해도 원본이 남습니다.
- **손상된 줄**: 건너뛰면 다음 저장 때 사라지므로, 줄 번호를 알리고 멈춥니다.

### 한계

두 터미널에서 동시에 저장하는 상황은 지원하지 않습니다. 파일 잠금이 없어 나중에 저장한 내용이 앞의 변경을 덮을 수 있습니다.
