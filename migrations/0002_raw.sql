-- 0002: RAW 계층 — 원본 그대로(스냅샷) 보관. 재수집은 새 스냅샷 행, 같은 스냅샷 재적재는 PK로 차단.
CREATE TABLE IF NOT EXISTS raw.ads_campaign_daily (
    tenant_id         text NOT NULL REFERENCES ops.tenants(id),
    ads_account_id    text NOT NULL,
    account_currency  char(3) NOT NULL,
    account_timezone  text NOT NULL,
    campaign_id       text NOT NULL,
    campaign_name     text NOT NULL,
    campaign_status   text,
    date_local        date NOT NULL,            -- 광고 계정 타임존 기준 날짜
    cost_micros       bigint NOT NULL CHECK (cost_micros >= 0),
    clicks            integer NOT NULL CHECK (clicks >= 0),
    impressions       integer NOT NULL CHECK (impressions >= 0),
    conversions       numeric(14,2) NOT NULL,   -- 플랫폼 보고 전환(귀속 모델/지연 영향)
    fetched_at        timestamptz NOT NULL,
    loaded_at         timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, ads_account_id, campaign_id, date_local, fetched_at)
);

-- click_view: gclid → campaign. 원문 click id 는 raw 에만 두고 staging 에는 해시만 내린다.
CREATE TABLE IF NOT EXISTS raw.ads_click_view (
    tenant_id         text NOT NULL REFERENCES ops.tenants(id),
    ads_account_id    text NOT NULL,
    gclid             text NOT NULL,
    campaign_id       text NOT NULL,
    click_date_local  date NOT NULL,
    fetched_at        timestamptz NOT NULL,
    loaded_at         timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, ads_account_id, gclid)
);

CREATE TABLE IF NOT EXISTS raw.ga4_reports (
    tenant_id          text NOT NULL REFERENCES ops.tenants(id),
    property_id        text NOT NULL,
    property_timezone  text NOT NULL,
    requested_report   text NOT NULL,
    date_local         date NOT NULL,
    dimension_json     jsonb NOT NULL,
    metric_json        jsonb NOT NULL,
    report_metadata    jsonb NOT NULL,          -- thresholding 등 경고
    requested_at       timestamptz NOT NULL,
    dims_key           text GENERATED ALWAYS AS (md5(dimension_json::text)) STORED,
    loaded_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, property_id, requested_report, date_local, dims_key, requested_at)
);

CREATE TABLE IF NOT EXISTS raw.hubspot_contacts (
    tenant_id   text NOT NULL REFERENCES ops.tenants(id),
    portal_id   bigint NOT NULL,
    contact_id  bigint NOT NULL,
    props_json  jsonb NOT NULL,
    created_at  timestamptz NOT NULL,
    updated_at  timestamptz NOT NULL,
    archived    boolean NOT NULL DEFAULT false,
    fetched_at  timestamptz NOT NULL,
    loaded_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, portal_id, contact_id, updated_at)
);

CREATE TABLE IF NOT EXISTS raw.hubspot_deals (
    tenant_id   text NOT NULL REFERENCES ops.tenants(id),
    portal_id   bigint NOT NULL,
    deal_id     bigint NOT NULL,
    props_json  jsonb NOT NULL,
    amount      numeric(18,2),
    currency    char(3),
    pipeline    text NOT NULL,
    stage       text NOT NULL,
    created_at  timestamptz NOT NULL,
    closed_at   timestamptz,
    updated_at  timestamptz NOT NULL,
    archived    boolean NOT NULL DEFAULT false,
    fetched_at  timestamptz NOT NULL,
    loaded_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, portal_id, deal_id, updated_at)
);

-- raw association 은 참조 무결성을 강제하지 않는다(원본 그대로). staging 에서 FK 로 강제.
CREATE TABLE IF NOT EXISTS raw.hubspot_associations (
    tenant_id            text NOT NULL REFERENCES ops.tenants(id),
    portal_id            bigint NOT NULL,
    contact_id           bigint NOT NULL,
    deal_id              bigint NOT NULL,
    association_type_id  integer NOT NULL,
    association_label    text,
    fetched_at           timestamptz NOT NULL,
    loaded_at            timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, portal_id, contact_id, deal_id, association_type_id)
);

-- 환율은 tenant 공통 참조 데이터. provider 별로 근거 보존.
CREATE TABLE IF NOT EXISTS raw.fx_rates (
    rate_date  date NOT NULL,
    from_ccy   char(3) NOT NULL,
    to_ccy     char(3) NOT NULL,
    rate       numeric(18,6) NOT NULL CHECK (rate > 0),
    provider   text NOT NULL,
    loaded_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (rate_date, from_ccy, to_ccy, provider)
);
