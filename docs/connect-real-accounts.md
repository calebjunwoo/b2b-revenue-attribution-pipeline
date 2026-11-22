# 실제 광고·분석·CRM 계정 연결 안내 (사용자용)

> 문서 확인 날짜: **2026-11-23**. 아래 공식 문서 링크는 이 날짜에 열어 확인했다. 플랫폼 정책은 자주 바뀌므로 연결 직전에 다시 확인할 것.
> 이 시스템은 **읽기만** 한다. 광고·CRM 변경, 고객 데이터 업로드, 오프라인 전환 전송 경로는 코드에 없다
> (`rie/connectors/live_http.py` 의 허용 목록 밖 요청은 네트워크에 닿기 전에 거부된다).
> 비밀값(클라이언트 보안 비밀, refresh token, HubSpot 토큰)은 **macOS Keychain 에만** 저장되고, 화면·로그·파일·채팅에 나오지 않는다.
> **비밀값을 Claude 와의 채팅에 붙여 넣지 마세요.** 아래 명령은 모두 직접 터미널에서 실행합니다.

## 0. 이 사용자의 연결 구성 (2026-11-23 확정)

| 항목 | 값 | 이 안내에서의 처리 |
|---|---|---|
| Google Ads | 광고 계정 1개, **MCC 없음** | `login-customer-id` 생략 (init-tenant 에서 MCC 질문에 Enter) |
| GA4 | 속성 있음 | property ID 만 필요 |
| HubSpot | 계정 있음 | service key 1개 발급 |
| Google 로그인 | 2024년에 만든 패스키 있음 | refresh token 발급 조건 충족 (새 패스키 7일 지연 문제 없음) |
| Cloud 프로젝트 | **이 프로젝트 전용**으로 새로 만듦 | Mosaic 세션과 Cloud 프로젝트·OAuth 클라이언트를 공유하지 않음 (기획서의 독립 운영 원칙) |

준비물:
- [ ] 이 저장소의 `.venv`, 로컬 PostgreSQL 실행 중
- [ ] Google Ads 고객 ID(10자리), GA4 property ID, HubSpot portal(hub) ID
- [ ] 회사 내부 승인: 어떤 데이터를 어떤 목적으로 읽는지, 보관 기간 (기획서 §5, §8)

## 1. 최소 권한 (scope)

| 소스 | 요청하는 권한 | 비고 |
|---|---|---|
| GA4 Data API | `https://www.googleapis.com/auth/analytics.readonly` | 읽기 전용 scope. property 역할은 **뷰어(Viewer)** 면 충분 |
| Google Ads API | `https://www.googleapis.com/auth/adwords` | Google Ads 는 **읽기 전용 OAuth scope 가 없다**. 그래서 ① 연결하는 Google 사용자에게 광고 계정 접근 수준 **읽기 전용(Read only)** 을 주고 ② 코드는 `googleAds:search` 의 `SELECT` 쿼리만 보낸다 |
| HubSpot | `crm.objects.contacts.read`, `crm.objects.deals.read`, `crm.schemas.contacts.read`, `crm.schemas.deals.read` | 모두 읽기. `.write` scope 는 켜지 말 것. contact↔deal association 조회에 별도 scope 가 필요한지는 공식 문서에서 확인하지 못함 **[확인 필요]** — smoke test 에서 403 이 나면 그때 추가 |

Google 동의 결과에 위 두 scope 외의 권한이 섞이면 인증 스크립트가 저장을 거부한다.

## 2. 비밀이 아닌 계정 설정 등록

```bash
.venv/bin/python -m rie.auth.setup init-tenant --tenant live1
```

통화·타임존, GA4 property ID, HubSpot portal ID, Google Ads 고객 ID 를 묻는다. **MCC 질문에는 Enter**(없음).
결과는 `config/tenants.local.json` (git 제외)에 저장된다. `tenant1`/`tenant2` 는 합성 데이터용 이름이라 쓸 수 없다.

## 3. Google (Ads + GA4) — OAuth 동의

### 3-1. Google Cloud 에서 한 번만 (이 프로젝트 전용 Cloud 프로젝트)

1. Google Cloud 콘솔에서 **새 프로젝트**를 만든다 (Mosaic 용 프로젝트와 별개).
2. 이 프로젝트에서 **Google Ads API** 와 **Google Analytics Data API** 를 사용 설정한다.
3. OAuth 동의 화면을 설정하고 scope 에 1번 표의 Google 두 개만 추가한다. 동의 화면을 '테스트' 상태로 둔다면 본인 Google 계정을 테스트 사용자로 추가한다.
4. OAuth 클라이언트 ID 를 **데스크톱 앱** 유형으로 만든다 (loopback `http://127.0.0.1:<port>` + PKCE — 스크립트가 처리).
5. **Google Ads API 접근 수준 신청 (필수):** 2026-09-09 에 developer token 이 종료되어, 이제 접근 수준은 **OAuth 클라이언트를 만든 Cloud 프로젝트**에 붙는다.
   - 새 프로젝트는 *Test* 수준이며 **운영 광고 계정을 읽을 수 없다**. Cloud Console → Google Ads API 개요 페이지에서 **Explorer** 를 신청한다 (운영 계정 하루 2,880 operation — 이 MVP 의 일 1회 수집에 충분, 대부분 자동 승인).
   - 무료 체험 결제 계정이나 정지된 결제 계정에 연결된 프로젝트는 승인이 거부될 수 있다.
   - 승인 전에 smoke test 를 돌리면 `CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION` 오류가 나고, 리포트에 Explorer 신청 안내가 표시된다.
   - **developer token 은 입력하지 않는다** (보내도 무시됨). 이 저장소는 보내지도 않는다.
6. 연결하는 Google 사용자가 광고 계정에 **읽기 전용** 이상으로 초대돼 있는지, GA4 속성에 **뷰어** 이상인지 확인한다. MCC 를 거치지 않으므로 `login-customer-id` 는 쓰지 않는다.

### 3-2. 동의 실행

```bash
.venv/bin/python -m rie.auth.setup google --tenant live1
```

- 클라이언트 ID 를 입력하고, 클라이언트 보안 비밀은 **입력이 화면에 보이지 않는** 칸에 붙여 넣는다.
- 브라우저에 Google 동의 화면이 열린다. **패스키로 로그인**한 뒤, **Google Ads** 와 **Google Analytics(읽기 전용)** 두 권한만 보이는지 확인하고 허용한다.
- 끝나면 터미널에 `Keychain 에 저장됨: ... (fp 1a2b3c4d)` 처럼 **지문(앞 8자리 해시)만** 나온다. access token 은 저장하지 않고 버린다.

## 4. HubSpot — service key 등록

2026-11-23 확인: HubSpot 은 legacy private app 신규 생성을 막았고(기존 계정 2026-10-26부터), 계정 하나에서 쓰는 API 연동에는
**service key** 를 쓰라고 안내한다. 기존 private app 토큰이 있다면 그것도 같은 방식으로 쓸 수 있다.

1. super admin 이거나 'Developer tools access' 권한이 있는 사용자로 HubSpot 에 로그인한다.
2. **Development > Keys > Service keys** → **Create service key**. (changelog 에는 Settings > Integrations > Service Keys 로도 안내됨. Fall 2026 changelog 는 이 기능을 public beta 로 표기.)
3. 이름(예: `rie-readonly`) → **Add new scope** 로 1번 표의 HubSpot 읽기 scope 4개만 선택 → Update → Create.
4. 키를 열어 **Show → Copy** 한 뒤 바로 아래 명령의 숨김 입력에 붙여 넣는다 (다른 곳에 저장하지 않는다).

```bash
.venv/bin/python -m rie.auth.setup hubspot --tenant live1
```

- 토큰은 `Authorization: Bearer <key>` 로 쓰인다. 만료 시각은 문서에 없고, HubSpot 은 약 6개월마다 교체(Rotate)를 권장한다. 교체하면 위 명령을 다시 실행한다.
- 한도(문서 기준): 앱당 10초에 100회(Free/Starter)·190회(Pro/Enterprise), search 는 초당 5회, association 은 10초에 100~150회. 커넥터는 초당 4회 이하로 보낸다.
- API 버전: 커넥터는 지금도 유효한 `/crm/v3/objects/*`, `/crm/v4/associations/*` 를 쓴다. HubSpot 은 날짜 기반 버전(`/crm/objects/2026-09/...`)으로 옮기는 중이고 v4 지원은 2027-03-30, v1~v3 는 2027-09 에 끝난다 → **2027-03 전에 날짜 기반 경로로 전환 필요** (별도 작업).

## 5. 저장 상태 확인·삭제

```bash
.venv/bin/python -m rie.auth.setup status --tenant live1
```

```bash
.venv/bin/python -m rie.auth.setup remove --tenant live1
```

`status` 는 값 대신 `stored (fp ........)` / `missing` 만 보여 준다. Google 쪽 권한 자체를 끊으려면 Google 계정의 "타사 앱 액세스"에서 앱을 삭제한다.

## 6. Smoke test (읽기만, 원본 대비 대조 리포트)

실제 호출은 **환경 변수 `RIE_ENABLE_LIVE_HTTP=1` 을 붙인 명령에서만** 일어난다. 소스별로 따로 실행한다.

```bash
RIE_ENABLE_LIVE_HTTP=1 .venv/bin/python -m rie.smoke --tenant live1 --source google_ads --days 7
```

```bash
RIE_ENABLE_LIVE_HTTP=1 .venv/bin/python -m rie.smoke --tenant live1 --source ga4 --days 7
```

```bash
RIE_ENABLE_LIVE_HTTP=1 .venv/bin/python -m rie.smoke --tenant live1 --source hubspot --max-pages 20
```

각 명령은:
1. 커넥터로 어제까지 N일(HubSpot 은 최대 N페이지)을 읽어 로컬 DB 의 `raw` 에 넣는다 (`rie_app` 역할, 이 tenant 행만).
2. 같은 범위를 원본 API 의 **집계 쿼리**로 따로 받는다 — Ads: 계정 단위 `FROM customer` 합계, GA4: 차원 없는 합계, HubSpot: search `total`.
3. 둘을 비교한 `reports/smoke_live1_<source>_<시각>.md` 를 만든다 (집계값만, 개인정보 없음, git 제외). 일치하면 `OK`, 아니면 `CHECK` 와 차이를 보여 준다.

차이가 나는 흔한 이유 (리포트 "참고"에도 적힘):
- Ads: 날짜는 **광고 계정 타임존** 기준. 삭제된 캠페인·지연 전환 재계산.
- GA4: 차원이 많을 때 `(other)` 행이나 thresholding (공식 문서의 reporting data expectations).
- HubSpot: `--max-pages` 로 일부만 받은 경우(같은 명령을 다시 실행하면 이어서 받음), 실행 중 새로 생긴 레코드.

HubSpot search 는 쿼리당 **최대 10,000건**, 페이지당 최대 200건, 계정당 **초당 5회** 제한이 있다(2026-11-23 확인).
커넥터는 초당 4회 이하로 보내고, 10,000건을 넘으면 조용히 빠뜨리지 않고 `search_limit_exceeded` 로 실패시킨다.

## 7. 연결 후 Claude 에게 알릴 것 (비밀값 없이)

- "live1 준비 완료" 와 smoke 결과(OK/CHECK)만 알려 주면 된다. 리포트 파일 경로를 알려 주면 집계 수치를 함께 검토한다.
- 그 전까지 Claude 는 실제 계정을 호출하지 않는다.

## 참고 공식 문서 (2026-11-23 확인)

| 내용 | 링크 |
|---|---|
| Google Ads OAuth (scope, login-customer-id) | https://developers.google.com/google-ads/api/docs/oauth/single-user-authentication |
| Google Ads API 접근 수준 (Test/Explorer/Basic/Standard) | https://developers.google.com/google-ads/api/docs/api-policy/access-levels |
| Google Ads developer token 종료 (2026-09-09) | https://developers.google.com/google-ads/api/docs/api-policy/developer-token |
| Google Ads 첫 호출 (Cloud 프로젝트 접근 수준, CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION) | https://developers.google.com/google-ads/api/docs/get-started/make-first-call |
| Google Ads API 버전 (v26.2 최신) / 종료 일정 | https://developers.google.com/google-ads/api/docs/release-notes · https://developers.google.com/google-ads/api/docs/sunset-dates |
| GA4 Data API (analytics.readonly, v1beta runReport) | https://developers.google.com/analytics/devguides/reporting/data/v1/quickstart-client-libraries |
| 데스크톱 앱 OAuth (loopback, PKCE) | https://developers.google.com/identity/protocols/oauth2/native-app |
| HubSpot legacy private apps (신규 생성 불가) | https://developers.hubspot.com/docs/apps/legacy-apps/private-apps/overview · https://developers.hubspot.com/changelog/legacy-private-app-creation-sunset |
| HubSpot service keys (발급·교체 절차) | https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/account-service-keys |
| HubSpot Fall 2026 changelog / 레거시 API 지원 종료 일정 | https://developers.hubspot.com/changelog/fall-2026-spotlight · https://developers.hubspot.com/changelog/legacy-apis-and-legacy-apps-whats-going-unsupported-and-when |
| HubSpot 사용 한도 | https://developers.hubspot.com/docs/developer-tooling/platform/usage-guidelines |
| HubSpot scope 목록 | https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/scopes |
| HubSpot CRM search 한도 | https://developers.hubspot.com/docs/api-reference/search/guide |

## 사용자가 할 일 (요약)

1. Google Cloud 에 이 프로젝트 전용 프로젝트 생성 → Ads API·Analytics Data API 사용 설정 → 데스크톱 OAuth 클라이언트 생성
2. 같은 프로젝트에서 **Google Ads API Explorer 접근 신청** (승인 확인)
3. `init-tenant` → `google` → `hubspot` 순서로 인증 스크립트 실행 (MCC 질문은 Enter)
4. HubSpot 에서 읽기 scope 4개짜리 service key 발급 후 `hubspot` 명령에 붙여 넣기
5. `status` 로 저장 확인 → smoke test 3개 실행 → 결과(OK/CHECK)와 리포트 경로만 Claude 에게 알리기
