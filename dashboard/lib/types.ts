import type { Unit } from "./format";

export interface Metadata {
  tenant_id: string;
  date_basis: string;
  timezone: string;
  currency: string;
  source_systems: string[];
  model: string | null;
  join_coverage: string | null;
  last_refreshed_at: string | null;
  last_synced_at: string | null;
  warnings: string[];
  [k: string]: unknown;
}

export interface Envelope<T> { data: T; metadata: Metadata }

export interface Period { period_label: string; period_start: string; period_end: string; is_partial: boolean }

export interface Kpi {
  period_label: string;
  kpi_order: number;
  kpi_name: string;
  value: string | null;
  unit: Unit;
  currency: string | null;
  date_basis: string;
  source_systems: string[];
  model: string | null;
  completeness: string;
  join_coverage: string | null;
  numerator: string | null;
  denominator: string | null;
  warnings: string[];
  sql_ref: string;
}

export interface Overview { period: Period; kpis: Kpi[] }
