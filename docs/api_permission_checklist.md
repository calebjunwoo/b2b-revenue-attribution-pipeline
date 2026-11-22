# 다음 단계(W3~W4) API 권한 점검 목록

> W1~W2 에서는 어떤 실제 계정에도 연결하지 않았다. 아래 항목은 **사용자 승인 후** 실계정 연결 단계에서
> 하나씩 확인할 목록이다. 모든 항목은 플랫폼 공식 문서와 실제 계정 화면으로 확인하고, 확인 날짜와 근거 링크를 적는다.
> 이 목록의 세부 사항(스코프 이름, 제한, 필드명)은 2026-11-21 기준 기억에 의존한 초안이므로 전부 **[확인 필요]**.

## 0. 공통 (연결 전에 먼저)

- [ ] 사용자(고객사)의 서면 승인: 어떤 계정을, 어떤 목적으로, 얼마 동안 읽는지
- [ ] 개인정보 처리 근거·동의 범위 확인 (CRM 이메일, 클릭 ID 수집·보관 목적)
- [ ] 보관 기간·삭제 요청 전파 절차 (HubSpot 삭제 → raw/staging 삭제)
- [ ] secret 은 secret manager 에만 저장, `ops.connections.secret_ref` 에는 참조 이름만
- [ ] 읽기 전용 원칙: 쓰기 API 를 호출하는 코드 경로가 없음을 코드 리뷰·테스트(`tests/test_safety.py`)로 재확인
- [ ] 429/quota 초과 시 지수 backoff + 최대 재시도 횟수 제한, `ops.sync_runs.error_code` 기록
- [ ] tenant 별 연결 분리 (한 토큰으로 여러 고객사 데이터를 읽지 않음)

## 1. Google Ads API

- [ ] Cloud 프로젝트 접근 수준이 Explorer 이상인지 (developer token 은 2026-09-09 종료, Test 수준은 운영 계정 불가) — docs/connect-real-accounts.md 3-1
- [ ] OAuth 스코프 `https://www.googleapis.com/auth/adwords` — 읽기 전용 스코프가 따로 없다고 알려져 있음 → **계정 사용자 권한을 "읽기 전용(Read only)"으로 부여**해서 쓰기를 막는지 확인
- [ ] MCC(관리자 계정) 경유 시 `login-customer-id` 와 접근 가능한 하위 계정 목록
- [ ] 계정별 `customer.currency_code`, `customer.time_zone` 조회 → `raw.ads_campaign_daily.account_currency/timezone` 과 일치
- [ ] GAQL `campaign` 리포트: `segments.date`, `metrics.cost_micros`, `metrics.clicks`, `metrics.impressions`, `metrics.conversions` 접근
- [ ] `click_view` 조회 가능 여부, 하루 단위 필터 요구, 조회 가능 기간(보존 기간) → gclid direct 매칭의 한계 문서화
- [ ] 전환 지표 재계산(지연 전환) 범위 → 재수집 창(최근 N일) 결정
- [ ] 사용 중인 API 버전과 sunset 일정
- [ ] **하지 않음:** offline conversion 업로드, Data Manager API, 캠페인/예산 변경 (P1 이후 별도 승인 프로젝트)

## 2. GA4 Data API

- [ ] 스코프 `https://www.googleapis.com/auth/analytics.readonly`
- [ ] 서비스 계정(또는 OAuth 사용자)을 property 에 **Viewer** 로 추가
- [ ] property 타임존·통화 확인 → `raw.ga4_reports.property_timezone`
- [ ] `runReport` 차원 `date`, `sessionSource`, `sessionMedium`, `sessionCampaignName` / 지표 `sessions`, `keyEvents` (key event 이름 `generate_lead` 존재 여부)
- [ ] 응답 metadata 의 thresholding / sampling 표시 필드명 확인 → `report_metadata.subject_to_thresholding` 매핑
- [ ] property 별 token quota(일/시간/동시) 와 `returnPropertyQuota` 기록
- [ ] UI 수치와 API 수치 차이 사례 1개 이상 기록
- [ ] (선택) BigQuery export 가 필요한지 — 별도 승인·비용 검토

## 3. HubSpot CRM API

- [ ] HubSpot service key(legacy private app 신규 생성 불가)와 Keychain 보관 — docs/connect-real-accounts.md 4
- [ ] 스코프: `crm.objects.contacts.read`, `crm.objects.deals.read`, `crm.schemas.contacts.read`, `crm.schemas.deals.read` (속성 정의 조회) — **write 스코프 미요청**
- [ ] contact 속성 실제 이름: `email`, `createdate`, `lifecyclestage`, MQL/SQL 진입일 속성(`hs_lifecyclestage_*_date` 또는 `hs_v2_date_entered_*`), UTM 캡처 속성, gclid 속성(`hs_google_click_id` 여부), gbraid/wbraid
- [ ] deal 속성: `amount`, `deal_currency_code`, `pipeline`, `dealstage`, `createdate`, `closedate`, 다중 통화 사용 여부와 환율 속성
- [ ] 파이프라인·stage ID 목록 (Pipelines API) → `is_new_business`, won/lost stage 매핑표
- [ ] associations v4: contact↔deal type id, label 목록, 페이지네이션
- [ ] 변경 이력: `propertiesWithHistory` 로 lifecycle 변경 이력 확보 가능 여부 → `staging.funnel_stage_events`
- [ ] 삭제/보관 레코드 조회(`archived=true`)와 병합(merge)된 contact 처리
- [ ] 증분 수집 커서(`lastmodifieddate`/`hs_lastmodifieddate`) + search API 결과 상한 → 재시작 커서 설계
- [ ] 플랜별 rate limit (burst/일일) 과 429 응답 헤더
- [ ] 2026 API 버전·라우팅 변경 사항 (기획서 13장 링크) 반영 여부

## 4. 연결 후 첫 대조 (W8 출구 기준과 연결)

- [ ] Google Ads UI 의 동일 기간 비용·클릭과 `mart.spend_daily` 합계 차이 및 이유
- [ ] GA4 UI 탐색 보고서와 `staging.ga4_daily` 차이 및 이유
- [ ] HubSpot deal 보고서의 closed-won 합계와 `mart.deal_revenue` 차이 및 이유
- [ ] 실데이터 match coverage(`mart.match_coverage`) 기준선 기록 → 목표 설정
