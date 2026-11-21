# Data Dictionary — Revenue Intelligence Engine (v0.1, 2026-11-21)

> 상태: **합성 데이터 기준 초안.** 실제 Google Ads / GA4 / HubSpot 계정에 연결해 확인한 내용이 아니다.
> 표기: **[가정]** = 회사(tenant)별로 합의해야 하는 정의, 지금은 이 저장소가 임시로 정한 값.
> **[확인 필요]** = 플랫폼 문서·실계정으로 W3~W4 에 검증해야 하는 사실.
> 이 문서와 `sql/`, `rie/oracle.py` 가 어긋나면 버그다. 규칙을 바꾸면 세 곳을 같이 바꾸고 버전을 올린다.

## 1. 범위와 원칙

- 퍼널: `Ad Spend → Leads → MQL → SQL → Opportunity → Closed-won` (B2B, 신규 사업 파이프라인).
- 계층: `raw`(원본 스냅샷) → `staging`(정규화·병합·매칭) → `mart`(KPI·대시보드). 운영 메타는 `ops`.
- **결정적(deterministic) 매칭만** 사용한다. 확률/유사도/AI 추정 연결은 없다(`staging.identity_matches.match_kind` CHECK 제약).
- 근거가 없으면 `unknown`, 근거끼리 모순이면 `conflicted` 로 **보류**하고 `mart.unmatched_pool` 에 이유와 함께 남긴다.
- 모든 KPI 행은 `date_basis`, `source_systems`, `currency`, `completeness`(+귀속 KPI 는 `join_coverage`), `warnings`, `sql_ref` 를 가진다.
- `NULL` 은 "계산 불가"(분모 0, 환산 불가 등)이고 `0` 과 다르다.
- 귀속(attribution) ≠ 상관관계 ≠ 증분 효과(causal lift). 이 시스템은 귀속까지만 계산한다.

## 2. 원천 시스템별 정의

### 2.1 Google Ads (`raw.ads_campaign_daily`, `raw.ads_click_view`)

| 필드 | 단위/형식 | 설명 |
|---|---|---|
| `cost_micros` | 정수, 계정 통화 × 1,000,000 | 광고비. `cost = cost_micros / 1e6` (staging). |
| `account_currency` | ISO 4217 | 계정 생성 시 고정 **[확인 필요: 계정별 실제 값]**. |
| `account_timezone` | IANA tz | 계정 생성 시 고정. `date_local`(=`segments.date`)은 **이 타임존 기준 날짜**. |
| `clicks`, `impressions` | 정수 | 플랫폼 집계. |
| `conversions` | 소수 | 플랫폼이 보고한 전환. 전환 액션 설정·귀속 모델·전환 지연의 영향을 받고, 나중에 다시 계산된다 → CRM 리드와 동일시하지 않는다(`aggregate_only`). |
| `fetched_at` | timestamptz (UTC) | 수집 시각. 같은 (campaign, date) 를 다시 수집하면 새 스냅샷 행. staging 은 최신 `fetched_at` 사용. |
| `click_view.gclid` → `campaign_id` | 문자열 | gclid 를 캠페인으로 확정하는 **유일한 direct 근거**. **[확인 필요]** click_view 는 하루 단위 조회와 최근 기간 제한이 있다고 알려져 있으므로 W3 에서 보존 기간과 쿼리 제약을 실제 API 문서로 확인. |

합성 fixture: 계정 2개 — `1110000001` (AUD, Australia/Melbourne, 캠페인 2001~2003), `1110000002` (USD, America/Los_Angeles, 캠페인 2101~2102).

### 2.2 GA4 (`raw.ga4_reports`)

| 필드 | 설명 |
|---|---|
| `date_local` | **property 타임존** 기준 날짜. |
| `dimension_json` | `sessionSource`, `sessionMedium`, `sessionCampaignName` (세션 단위 차원). |
| `metric_json.sessions` | 세션 수. **사람 수가 아니다.** |
| `metric_json["keyEvents:generate_lead"]` | key event 수. **CRM contact 생성과 같지 않다.** |
| `report_metadata.subject_to_thresholding` | 응답(그 날짜 보고서) 단위 표시. true 면 그날 일부 행이 숨겨졌을 수 있다 → 그날 모든 행이 completeness 에서 빠지고 경고. **[확인 필요]** Data API 응답 metadata 의 실제 필드명(`subjectToThresholding` 으로 가정). |
| `requested_at` | 요청 시각. 최근 날짜는 처리 지연으로 값이 바뀔 수 있어 재요청 스냅샷을 둔다. |

GA4 사용자/세션을 HubSpot contact 와 개인 단위로 연결하지 않는다. GA4 KPI 는 항상 `aggregate_only` 경고를 단다.

### 2.3 HubSpot (`raw.hubspot_contacts`, `raw.hubspot_deals`, `raw.hubspot_associations`)

**타임스탬프:** API 가 주는 ISO-8601 UTC 문자열을 `timestamptz` 로 저장하고, 보고용 날짜는 tenant 보고 타임존으로 변환한다.

Contact 속성 (props_json):

| 속성 | 용도 | 비고 |
|---|---|---|
| `email` | 사람 단위 병합 키 | staging 에는 `sha256(lower(trim(email)))` 만 저장, 원문 미저장. |
| `createdate` | Lead 생성 시각 | |
| `lifecyclestage` | 현재 단계 | 내부값: subscriber, lead, marketingqualifiedlead, salesqualifiedlead, opportunity, customer, evangelist, other. |
| `hs_lifecyclestage_marketingqualifiedlead_date` | MQL 진입 시각 | **[가정]** MQL = 이 속성이 있는 사람. **[확인 필요]** 포털에 따라 `hs_v2_date_entered_*` 계열 속성을 써야 할 수 있음. |
| `hs_lifecyclestage_salesqualifiedlead_date` | SQL 진입 시각 | **[가정]** SQL = 이 속성이 있는 사람. |
| `utm_source`, `utm_medium`, `utm_campaign` | 선언된 출처 | **[가정]** 폼 hidden field 로 캡처한 사용자 정의 속성. 표준 속성이 아님. |
| `hs_google_click_id` | gclid | **[가정/확인 필요]** HubSpot 광고 연동 또는 hidden field 로 캡처된 gclid. 실제 포털의 속성명 확인. |
| `gbraid`, `wbraid` | iOS 앱/웹 측정용 클릭 파라미터 | **[가정]** 사용자 정의 속성. 개별 클릭 → 캠페인 조회가 불가하다고 보고 `aggregate_only` 근거로만 사용. |
| `hs_analytics_source` | HubSpot original source (자동 분류) | `PAID_SEARCH` 일 때만 `aggregate_only` 근거. 다른 값은 MVP 에서 귀속에 쓰지 않음 **[가정]**. |

Deal:

| 필드 | 설명 |
|---|---|
| `amount` | 거래 금액(문자열 → numeric). NULL 가능. **[가정]** 세금·할인·환불 반영 여부는 포털 정책 확인 전까지 "closed-won deal amount" 로만 부른다. |
| `currency` (`deal_currency_code`) | ISO 4217. 다중 통화 포털이면 deal 별로 다름. |
| `pipeline` | `default` = 신규 사업 **[가정]**. `renewals` 등 다른 파이프라인은 신규 KPI 에서 제외. |
| `stage` (`dealstage`) | 기본 파이프라인 내부값: appointmentscheduled, qualifiedtobuy, presentationscheduled, decisionmakerboughtin, contractsent, closedwon, closedlost. **[확인 필요]** 포털별 사용자 정의 stage ID 매핑. |
| `createdate`, `closedate` | 생성/마감 시각 (UTC). |
| `archived` | 삭제(보관)된 레코드. staging 에서 제외, 참조는 `unmatched_pool` 로. |

Association: `association_type_id = 4` (contact → deal, HubSpot 기본 정의) **[확인 필요: v4 API 의 type id/label]**. 라벨(예: "Decision maker")은 저장만 하고 MVP 규칙에는 쓰지 않는다.

## 3. 타임존과 date_basis

- tenant 보고 타임존: `ops.tenants.reporting_timezone` (fixture: `Australia/Melbourne`, 2026-10-04 에 AEST+10 → AEDT+11).
- HubSpot 시각은 UTC → 보고 타임존 날짜로 변환. 예: `2026-09-30T14:30Z` = 멜버른 `2026-10-01 00:30` → **10월 리드**.
- Google Ads·GA4 는 일 단위로만 오므로 **재분배하지 않고** 각 계정/property 타임존 날짜를 그대로 쓴다. 계정 타임존이 보고 타임존과 다르면 경고 `account_timezone_differs_from_reporting_timezone`.

| date_basis | 뜻 |
|---|---|
| `ads_account_local_date` | Google Ads 계정 타임존 날짜 (`segments.date`) |
| `ga4_property_local_date` | GA4 property 타임존 날짜 |
| `lead_created` | 사람(병합 후)의 최초 contact `createdate`, 보고 타임존 |
| `mql_entered` / `sql_entered` | 사람의 MQL/SQL 진입 시각(여러 contact 중 가장 이른 값), 보고 타임존 |
| `deal_created` / `deal_closed` | deal `createdate` / `closedate`, 보고 타임존 |
| `a:x\|b:y` | 비율 KPI 의 분자·분모 기준이 다름 (경고 `mixed_date_basis`) |

## 4. 통화와 환율

- tenant 기준 통화: `ops.tenants.base_currency` (fixture: AUD).
- 환율: `raw.fx_rates(rate_date, from_ccy, to_ccy, rate, provider)` → `staging.fx_rates` (같은 날짜·쌍에 provider 가 여럿이면 이름순 첫 번째). **[가정]** 실서비스 환율 출처(중앙은행 고시 등)는 미정.
- 적용 날짜: 광고비 = `date_local`, pipeline = deal 생성일(보고 타임존), 수주액 = deal 마감일(보고 타임존).
- 계산: `round(amount × rate, 2)` 를 **행마다** 한 뒤 합산 (ROUND_HALF_UP).
- **환율이 없으면 합산하지 않는다** (fixture 의 JPY deal). 해당 금액은 KPI 에서 빠지고 completeness 가 낮아지며 `unmatched_pool(reason=missing_fx_rate)` 에 남는다.

## 5. 연결 키

### 5.1 키 목록

| 키 | 위치 | 연결 대상 | 신뢰도 |
|---|---|---|---|
| gclid (`hs_google_click_id`) | HubSpot contact ↔ Ads click_view | 특정 캠페인 | `direct` (click_view 에서 찾았을 때만) |
| `utm_campaign` = 캠페인 이름(정규화) 또는 campaign_id | HubSpot contact ↔ Ads 캠페인 차원 | 특정 캠페인 | `declared` |
| `utm_medium` → 광고 외 채널 | HubSpot contact | 채널(email 등) | `declared` (캠페인 없음) |
| utm 이 paid search 인데 캠페인 미확정 / gbraid·wbraid / `hs_analytics_source=PAID_SEARCH` | HubSpot contact | paid_search 채널(플랫폼 단위) | `aggregate_only` |
| email (정확 일치, 해시) | contact ↔ contact | 같은 사람 | 병합 (`email_hash_dedupe`) |
| association | contact ↔ deal | deal | `crm_association` |

정규화: 텍스트는 `공백 묶기 → 앞뒤 공백 제거 → 소문자`, 빈 문자열은 NULL (`staging.norm_text`). 이메일은 `trim → lower`. 이메일이 없으면 contact 하나가 한 사람이며 **다른 필드로 병합하지 않는다**.

### 5.2 utm_medium → 채널

| utm_medium (정규화) | 채널 |
|---|---|
| cpc, ppc, paid_search, paidsearch | paid_search |
| email, newsletter | email |
| paid_social, paidsocial | paid_social |
| social, organic_social | organic_social |
| referral | referral |
| organic | organic_search |
| 그 밖의 값, 또는 medium 없이 source 만 | other |
| 둘 다 없음 | (없음) |

**[가정]** 회사별 UTM 규칙집으로 교체해야 한다.

## 6. 매칭·귀속 규칙 (model = `deterministic_v1`)

귀속 키는 `channel|campaign_ref` 문자열이다 (예: `paid_search|2001`, `email|utm:nov_newsletter`, aggregate 는 `paid_search|`).

### 6.1 Contact 단위

1. **click 근거**: gclid 해시가 `staging.ads_clicks` 에 있으면 `paid_search|<campaign>`.
2. **UTM 근거**: utm_campaign 이 캠페인 이름 또는 ID 와 정확히 같으면 `paid_search|<campaign>`; 아니고 채널이 paid_search 가 아니면 `<channel>|utm:<utm_campaign>`.
3. 판정:
   - click 과 UTM 이 둘 다 있는데 키가 다르면 → `conflicted` (`click_vs_utm_conflict`)
   - click 있음 → `direct`
   - UTM 있음 → `declared`
   - paid_search UTM(캠페인 미확정) / gbraid·wbraid / `hs_analytics_source=PAID_SEARCH` → `aggregate_only`
   - 아무것도 없음 → `unknown` (`gclid_not_in_click_view` 또는 `no_tracking_evidence`)

### 6.2 Person 단위 (같은 이메일의 contact 묶음)

- contact 중 하나라도 conflicted → `conflicted` (`contact_level_conflict`)
- direct/declared contact 들의 키가 2개 이상 → `conflicted` (`duplicate_contacts_disagree`)
- 키가 1개 → 그 키, 레벨은 그 중 가장 강한 것(direct > declared)
- 키는 없고 aggregate_only 가 있으면 → `aggregate_only`
- 아니면 `unknown`

### 6.3 Deal 단위 (association → 사람)

- 연결된(보관되지 않은) 사람이 없음 → `unknown` (`no_associated_contacts`)
- 연결된 사람 중 하나라도 conflicted → `conflicted` (`associated_person_conflicted`)
- 연결된 사람들의 direct/declared 키가 2개 이상 → `conflicted` (`associated_persons_disagree`)
- 키 1개 → 그 키 (unknown 인 동료는 반대 근거가 아니므로 무시)
- 키 없고 aggregate_only 가 있으면 → `aggregate_only`, 아니면 `unknown`

**1:N 정책:** 한 사람이 여러 deal 에 연결되면 각 deal 이 그 사람의 귀속을 그대로 받는다.
**N:M 정책:** deal 하나에 여러 사람이 연결되면 위 규칙으로 **하나의 귀속만** 정한다. 금액을 나눠 주지 않는다(분할 귀속은 P1 의 모델 비교에서). 근거가 엇갈리면 임의로 고르지 않고 conflicted 로 보류한다. **[가정]**

### 6.4 신뢰도 레벨과 상태

| status | confidence_level | campaign_id |
|---|---|---|
| attributed | direct | 있음 (click_view 증거) |
| attributed | declared | 광고 캠페인이면 있음, 광고 외 채널이면 없음 |
| attributed | aggregate_only | 항상 없음 (플랫폼 단위 비교만) |
| unknown | unknown | 없음 |
| conflicted | unknown | 없음 |

DB CHECK 제약으로 강제한다 (`staging.attribution`).

## 7. KPI 20개 (`mart.kpi_results`, 월 단위, 11월은 1~15일 partial)

"신규 deal" = `pipeline='default'` 이고 보관되지 않은 deal. "paid 귀속" = `channel='paid_search'` 이고 `campaign_id` 가 있는(direct/declared) deal.

| # | KPI | 정의 | date_basis | source | completeness | 주의/경고 |
|---|---|---|---|---|---|---|
| 1 | spend | Σ round(cost × fx, 2) | ads_account_local_date | google_ads | 환산된 (캠페인×일) 행 / (캠페인 수 × 일수) | 누락 일자, 타임존 차이, 일별 환율 |
| 2 | clicks | Σ clicks | 〃 | google_ads | 존재 행 / 기대 행 | |
| 3 | impressions | Σ impressions | 〃 | google_ads | 〃 | |
| 4 | ads_platform_conversions | Σ 플랫폼 conversions | 〃 | google_ads | 〃 | CRM 검증 아님, aggregate_only |
| 5 | ga4_sessions_paid_search | Σ sessions (medium→paid_search) | ga4_property_local_date | ga4 | 1 − thresholding 행 비율 | 세션 ≠ 사람 |
| 6 | ga4_generate_lead_events | Σ keyEvents:generate_lead | 〃 | ga4 | 〃 | event ≠ contact |
| 7 | leads | 기간 내 생성된 사람 수 (이메일 병합 후) | lead_created | hubspot | 1 | |
| 8 | mqls | 기간 내 MQL 진입 사람 수 | mql_entered | hubspot | MQL 이상 단계 중 진입일 있는 비율 | **[가정]** MQL 정의 |
| 9 | sqls | 기간 내 SQL 진입 사람 수 | sql_entered | hubspot | SQL 이상 단계 중 진입일 있는 비율 | **[가정]** SQL 정의 |
| 10 | opportunities | 기간 내 생성된 신규 deal 수 | deal_created | hubspot | 1 | **[가정]** Opportunity = 신규 파이프라인 deal 생성 |
| 11 | pipeline_created | Σ 생성일 환율 기준 금액 | deal_created | hubspot | 금액·환율 있는 deal 비율 | 수주액 아님 |
| 12 | won_deals | 기간 내 closedwon 신규 deal 수 | deal_closed | hubspot | 1 | |
| 13 | closed_won_revenue | Σ 마감일 환율 기준 금액 | deal_closed | hubspot | 금액·환율 있는 won 비율 | 회계상 매출 인식 아님 |
| 14 | win_rate | won ÷ (won + lost), 같은 기간 마감 | deal_closed | hubspot | 1 | 분모 0 → NULL |
| 15 | cpl | spend ÷ leads | spend:…\|leads:… | google_ads, hubspot | spend 와 동일 | 분모에 광고 외 리드 포함 |
| 16 | cost_per_mql | spend ÷ mqls | mixed | 〃 | min(spend, mql) | 〃 |
| 17 | cost_per_sql | spend ÷ sqls | mixed | 〃 | min(spend, sql) | 〃 |
| 18 | paid_search_sourced_pipeline | Σ pipeline (paid 귀속 deal) | deal_created | hubspot, google_ads | pipeline 과 동일; join_coverage = direct/declared 신규 deal 비율 | aggregate/unknown/conflicted 제외, 인과 아님 |
| 19 | roas_attributed | paid 귀속 수주액 ÷ spend | mixed | 〃 | min(spend, revenue); join_coverage = won 중 direct/declared 비율 | 플랫폼 ROAS 아님, 인과 아님, 기간 코호트 불일치 |
| 20 | paid_media_cac_proxy | spend ÷ paid 귀속 won deal 수 | mixed | 〃 | spend 와 동일 | 광고비만 (전체 CAC 아님); **[가정]** won 신규 deal 1건 = 신규 고객 1명 |

금액은 소수 2자리, 비율은 4자리 반올림. 분모 0 → NULL. 기간 내 deal 이 0 건이면 합계는 0, deal 은 있는데 전부 환산 불가면 NULL.

## 8. 가정 목록 (tenant 합의 전 임시값)

| ID | 가정 | 바꿀 곳 |
|---|---|---|
| A1 | MQL/SQL = HubSpot lifecycle 진입일 속성 존재 | `sql/10_staging.sql`, `rie/oracle.py` |
| A2 | Opportunity = `default` 파이프라인 deal 생성 | `sql/10_staging.sql` (`is_new_business`) |
| A3 | Closed-won 금액 = deal `amount` (세금·할인·환불 미반영) | KPI 13, 19 |
| A4 | UTM/gclid/gbraid 는 contact 사용자 정의 속성으로 캡처됨 | §2.3 |
| A5 | 이메일 정확 일치만 같은 사람으로 병합 | `staging.contacts.person_id` |
| A6 | N:M deal 은 분할하지 않고 단일 귀속, 엇갈리면 conflicted | §6.3 |
| A7 | 환율 출처는 provider 이름순 첫 번째, 일별 환율 | §4 |
| A8 | `hs_analytics_source` 는 PAID_SEARCH 만 aggregate 근거 | §6.1 |
| A9 | won 신규 deal 1건 = 신규 고객 1명 (CAC proxy) | KPI 20 |
| A10 | 보고 기간 = 보고 타임존 기준 달력 월 | `mart.reporting_periods` |

## 9. 매핑 사례 (fixtures/tenant1/golden_cases.json)

규칙과 별도로 "의도"를 적은 36개 사례. `tests/test_matching.py::test_golden_cases` 가 SQL 결과와 대조한다.

| 사례 | 입력 | 기대 |
|---|---|---|
| 90001 | gclid(click_view: 2001) + UTM 2001 | direct 2001 |
| 90002 | gclid 만 (USD/LA 계정 2102) | direct 2102 |
| 90003 | utm_campaign `"  generic search AU "` | declared 2002 |
| 90004 | utm_campaign `"2003"` (ID) | declared 2003 |
| 90005 / 90006 / 90007 / 90019 | google/cpc 캠페인 없음 / original source 만 / gbraid 만 / 이름 오타 | aggregate_only, 캠페인 없음 |
| 90008 | 근거 없음 | unknown (no_tracking_evidence) |
| 90009 | click_view 에 없는 gclid | unknown (gclid_not_in_click_view) |
| 90010 | gclid 2001 vs UTM 2101 | conflicted |
| 90011+90111 | 같은 이메일(대소문자·공백 다름), 같은 캠페인 | 한 사람, direct 2002 |
| 90012+90112 | 같은 이메일, 다른 캠페인 | conflicted (duplicate_contacts_disagree) |
| 90013 | newsletter/email | declared email, 캠페인 없음 |
| 90014 / 90015 / 90016 | UTC 9/30 14:30, 10/31 13:15, 10/31 12:45 | 10월 / 11월(DST 후) / 10월 |
| 90017 | 보관된 contact | 제외 |
| 90018 / 90118 | 이메일 없음 | 별개의 두 사람 |
| 90020 | SQL 단계인데 MQL 진입일 없음 | MQL 미집계, completeness < 1 |
| 80001 | direct contact + 존재하지 않는 contact 연결 | direct 2001, 고아 연결은 보류 목록 |
| 80002 | 2001 사람 + 2002 사람 | conflicted |
| 80003 | 중복(비대표) contact 에 연결, NZD | 사람 단위 direct 2002, 환산 |
| 80004 / 80012 | unknown + declared / unknown + aggregate | declared 2003 / aggregate_only |
| 80005 / 80015 | 연결 없음 / 보관 contact 에만 연결 | unknown (no_associated_contacts) |
| 80006 / 80007 | JPY(환율 없음) / 금액 NULL | 매출 합계 제외 |
| 80008 | 보관된 deal | 제외 |
| 80009 | UTC 10/31 13:30 마감 | 11월 매출 |
| 80010 / 80011 | 한 사람의 deal 2개 (1:N) | 둘 다 direct 2102 |
| 80013 | renewals 파이프라인 | 신규 KPI 제외 |
| 80014 | 충돌 사람에 연결 | conflicted |

## 10. 변경 이력

| 버전 | 날짜 | 내용 |
|---|---|---|
| 0.1 | 2026-11-21 | W1~W2 초안 (합성 데이터 기준) |
| 0.2 | 2026-11-21 | GA4 thresholding 을 응답(일) 단위로 변경(fixture v2), 커넥터 경로 추가(`docs/connectors.md`), RLS |
