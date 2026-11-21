# 커넥터 (W3~W4) — 읽기 전용, 가짜 API 기반

> 실제 Google Ads / GA4 / HubSpot 계정에 연결하지 않았다. 기본 전송은 `DisabledTransport` 로,
> 요청을 만들기만 하고 보내지 않는다(시도하면 `TransportDisabled` → sync_runs `failed/transport_disabled`).
> 테스트는 `rie/connectors/fake_apis.py` 의 가짜 API(fixture 에서 결정적으로 생성)로만 돈다.
> 대표 응답 샘플: `fixtures/api_responses/*.json` (`python -m rie.connectors.fake_apis --record`).

## 구조

| 파일 | 역할 |
|---|---|
| `rie/connectors/base.py` | `Request`/`Response`, `Transport`, `DisabledTransport`, `RetryPolicy`, `Unit`, `SourceAdapter` 인터페이스 |
| `rie/connectors/google_ads.py` | `googleAds:search` (campaign 일별 지표, click_view) → `raw.ads_campaign_daily`, `raw.ads_click_view` |
| `rie/connectors/ga4.py` | `runReport` 하루 단위 → `raw.ga4_reports` |
| `rie/connectors/hubspot.py` | CRM v3 search(증분)·list(archived), v4 association batch read → `raw.hubspot_*` |
| `rie/connectors/runner.py` | 커서 이어받기 → 페이지 단위 커밋 → `ops.sync_runs` 기록 |
| `rie/connectors/factory.py` | tenant 설정으로 어댑터 3개 생성 (transport 기본값 = Disabled) |

## 공통 규칙

- **커밋 단위 = 응답 1페이지.** raw 삽입과 `ops.sync_runs.cursor` 갱신이 같은 트랜잭션 → 중간 실패 시 커밋된 페이지까지 남고, 다음 실행은 그 커서에서 이어 간다.
- **멱등:** raw PK 가 스냅샷 키(수집 시각 포함)라 같은 응답을 다시 넣어도 0행. 새 시각에 다시 받은 값은 새 스냅샷 → staging 이 최신만 사용.
- **재시도:** 429 와 500/502/503/504 만. `Retry-After` 우선, 없으면 `base × 2^(n-1)`(상한 `max_delay`). 최대 시도 1~10회로 제한(기본 5) — 무제한 재시도 불가. 그 밖의 4xx 는 즉시 실패.
- **기록:** `ops.sync_runs` 에 status, cursor, pages, rows_read, rows_inserted, http_retries, http_429, error_code(`rate_limited`, `http_403`, `transport_disabled`, `search_limit_exceeded` 등).
- **null 속성:** HubSpot 이 null 로 준 속성은 raw `props_json` 에 넣지 않는다(값 없음과 같게 취급).
- 모든 쓰기는 앱 역할 `rie_app` + `rie.tenant_id` 설정 안에서만 (RLS).

## 소스별 증분 커서

| 소스 | 커서 | 새 실행 시 |
|---|---|---|
| Google Ads | 계정 × {campaign, click} 의 다음 날짜 + pageToken, `complete` | campaign 은 `lookback_days`(기본 3)만큼 다시 읽음(지연 전환 재계산). click 은 이어서 |
| GA4 | 다음 날짜 + offset, `complete` | `lookback_days`(기본 3) 다시 요청 |
| HubSpot | phase(contacts 검색 → contacts 보관 → deals 검색 → deals 보관), after, 객체별 최대 수정 시각 | 직전 완료 실행의 최대 수정 시각 이후만 검색, 보관 목록은 매번 전체 |

## 가짜 응답과 fixture 의 관계

가짜 API 는 `as_of` 시각의 "현재 상태"를 돌려준다(레코드별 as_of 이전 최신 스냅샷). 그래서 커넥터 경로의 raw 는
fixture 경로보다 스냅샷 행이 적지만(과거 스냅샷은 API 로 다시 받을 수 없음), staging·mart·KPI 는 같아야 한다 —
`tests/test_connector_pipeline.py` 가 2 tenant × 11 테이블 체크섬과 KPI 기대값으로 확인한다.

**fixture v2 변경:** GA4 thresholding 표시는 API 에서 응답(보고서) 단위이므로, 생성기를 행 단위 → 날짜 단위로 바꿨다
(난수 순서는 그대로, 다른 데이터는 동일). 그 결과 KPI 값은 하나도 바뀌지 않았고 GA4 KPI 2개의 completeness 만 바뀌었다.

## [확인 필요] — 실계정 연결 전 공식 문서로 확인할 것

| 항목 | 현재 가정 |
|---|---|
| Google Ads API 버전 | `v22` (`API_VERSION`) |
| Google Ads page size | 서버 고정, 가짜에서는 작게 두어 pagination 경로 시험 |
| click_view | 하루 단위 `segments.date` 필터 필수, 조회 가능 기간 제한 |
| `metrics.conversions` 형식 | JSON number(double), int64 는 문자열 |
| GA4 key event 지표 이름 | `keyEvents:generate_lead` |
| GA4 thresholding 메타 필드 | `metadata.subjectToThresholding` (응답 단위) |
| GA4 quota | `returnPropertyQuota: true` 응답의 `propertyQuota` |
| HubSpot search | 결과 10,000건 상한(넘으면 `SearchLimitExceeded` 로 실패시킴), limit 최대 200, 날짜 필터 값 = ms epoch |
| HubSpot association | v4 batch read, contact↔deal 기본 typeId(deal→contact 3), 라벨 = USER_DEFINED, 연결 없는 입력의 응답 형식, 보관 deal 의 association 조회 |
| HubSpot association 변경 | deal `hs_lastmodifieddate` 를 바꾸지 않으면 association 만 바뀐 경우를 증분에서 놓침 → 주기적 전체 association 재조회 필요 여부 |
| HubSpot 429 | `Retry-After` 헤더 유무, 일일/버스트 한도 헤더 이름 |
| HubSpot 2026 API 버전·라우팅 | 기획서 13장 changelog |
| 환율 | 이 세 API 범위 밖. 출처 미정 → 지금은 fixture 로만 적재 |
