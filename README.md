# Revenue Intelligence Engine — W1~W2 (합성 데이터)

B2B 광고비 → 리드 → CRM 수주 퍼널을 **근거·연결 신뢰도·누락률과 함께** 계산하는 데이터 계약과 파이프라인.
기획서: `03_REVENUE_INTELLIGENCE_ENGINE.md` (9장 W1~W2, 12장 지시문).

> 이 저장소의 모든 숫자는 **시드 고정 합성 데이터**에서 나온 것이다. 실제 Google Ads / GA4 / HubSpot 계정과 연결하지 않았고,
> 실전 검증을 주장하지 않는다. 외부 API 호출, 광고·CRM 변경, 데이터 업로드, 배포 코드는 없다.

## 구성

| 경로 | 내용 |
|---|---|
| `data_dictionary.md` | 지표 단위·타임존·CRM 단계·연결 키·매칭 규칙·KPI 20개 정의·가정 목록 |
| `rie/generate.py` | 합성 데이터 생성기 (seed 42 → `fixtures/`) |
| `rie/load.py` | fixture → `raw` 적재 (재실행 시 0건 삽입) |
| `migrations/` | `ops` / `raw` / `staging` / `mart` 스키마 |
| `sql/10~50_*.sql` | staging 변환 → deterministic matching → mart → KPI → 품질 체크 |
| `rie/oracle.py` | DB 없이 fixture 에서 같은 규칙을 Python 으로 다시 계산하는 기대값 계산기 |
| `fixtures/tenant1/golden_cases.json` | 손으로 정의한 매핑 사례 36개 (의도 기준 기대값) |
| `fixtures/*/expected_kpis.json` | oracle 이 계산한 KPI 기대값 |
| `reports/kpi_results_tenant1.md` | KPI 결과 테이블 (SQL 값 vs 기대값) |
| `docs/ERD.md` | ERD (mermaid) |
| `docs/api_permission_checklist.md` | 다음 단계 API 권한 점검 목록 |
| `docs/test_log.txt` | 마지막 테스트 실행 로그 |

## 실행

요구사항: Python 3.15 (3.15.2 에서 확인), 로컬 PostgreSQL 18, 이 프로젝트 전용 DB `revenue_engine`.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

```bash
.venv/bin/python -m rie.generate --seed 42
```

```bash
.venv/bin/python -m rie.cli all
```

```bash
.venv/bin/python -m pytest -v
```

`rie.cli all` 은 마이그레이션 → 적재(tenant1, tenant2) → 변환 → `reports/kpi_results_tenant1.md` 작성까지 한다.
DB 주소는 `RIE_DATABASE_URL` (기본 `postgresql:///revenue_engine`, `.env.example` 참고).

**주의:** `pytest` 는 시작할 때 `revenue_engine` DB 의 `ops/raw/staging/mart` 스키마를 지우고 다시 만든다
(`tests/conftest.py`, DB 이름이 `revenue_engine`/`revenue_engine_test` 가 아니면 중단). 합성 데이터만 있다는 전제.

## 합성 데이터 (tenant1)

contact 1,023건(무작위 1,000 + golden 23, 스냅샷 1,086행, 이메일 병합 후 사람 956명), deal 180건(보관 3건 제외 시 177), association 216건, 광고 일별 555행(계정 2개·캠페인 5개·107일),
GA4 990행, click_view 482행, 환율 238행. 의도적으로 넣은 문제:
UTM 누락, 이메일 대소문자·공백만 다른 중복 contact, gclid↔UTM 충돌, 중복 contact 간 캠페인 충돌, 1:N·N:M association,
AUD/USD/NZD/JPY(JPY 환율 없음), UTC↔멜버른 월 경계와 DST 전환, 고아·보관 레코드 참조, 재수집 스냅샷, 광고 일자 누락,
GA4 thresholding, 금액 NULL, renewals 파이프라인. tenant2 는 같은 contact ID·캠페인 이름을 재사용하는 격리 테스트용 소형 tenant.

## 매칭 원칙 (요약)

- gclid 가 Google Ads click_view 에 있을 때만 `direct`. UTM 캠페인이 정확히 일치하면 `declared`. paid search 라는 것만 알면 `aggregate_only`(캠페인 없음). 근거 없으면 `unknown`.
- 근거가 서로 다르면 고르지 않고 `conflicted` 로 보류. contact → 사람(이메일 해시) → deal(association) 순으로 같은 규칙 적용.
- 모든 보류 건은 `mart.unmatched_pool` 에 이유 코드와 함께 남는다. 자세한 규칙은 `data_dictionary.md` §6.

## 검증 방식

1. **독립 계산 대조:** `rie/oracle.py` 가 SQL 과 코드를 공유하지 않고 fixture 를 읽어 같은 규칙을 계산 →
   모든 contact/사람/deal 의 귀속과 2 tenant × 4 기간 × 20 KPI(값·completeness·join_coverage)를 SQL 결과와 비교.
2. **의도 대조:** golden case 36개를 SQL 결과와 비교.
3. **멱등성:** 재적재 시 0행 삽입, 재빌드 전후 staging/mart 체크섬 동일, 마이그레이션 재실행 no-op.
4. **참조 무결성:** staging association FK, 고아·보관 참조는 보류 목록과 품질 체크로 노출.
5. **격리:** 같은 소스 ID·캠페인 이름을 쓰는 tenant2 가 tenant1 재빌드에 영향받지 않음.
6. **변이 확인(수동):** 사람 단위 타임존 변환을 UTC 로 바꾸면 KPI·golden 테스트 5개가 실패, deal 충돌 규칙을 끄면 2개가 실패하는 것을 확인.

## 한계 / 아직 안 한 것

- 실제 API 응답 형식·속성명은 미확인 (`data_dictionary.md` 의 [확인 필요] 항목, `docs/api_permission_checklist.md`).
- oracle 과 SQL 은 같은 사람이 같은 문서를 보고 두 번 구현한 것이다. 문서 자체의 오류는 golden case 와 사람 리뷰로만 잡힌다.
- Row-level security 미적용 (현재는 모든 쿼리의 tenant 필터 + 격리 테스트). 운영 전 RLS·RBAC 필요.
- dbt 대신 pytest + SQL. FastAPI 메트릭 API, 대시보드, 커넥터는 W3 이후.
