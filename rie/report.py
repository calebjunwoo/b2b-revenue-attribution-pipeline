"""Writes the KPI results table (SQL value vs independently computed expected value) as Markdown."""
from decimal import Decimal
from pathlib import Path

from rie.config import FIXTURES
from rie.db import set_tenant
from rie.oracle import compute_expected


def fmt(v):
    if v is None:
        return "NULL"
    d = Decimal(v)
    return f"{d:,.4f}".rstrip("0").rstrip(".") if d % 1 else f"{d:,.0f}"


def write_report(conn, tenant: str, path: Path) -> Path:
    exp = compute_expected(FIXTURES / tenant)["kpis"]
    set_tenant(conn, tenant)
    rows = conn.execute(
        "SELECT period_label, kpi_order, kpi_name, value, unit, currency, date_basis, source_systems, model, "
        "completeness, join_coverage, warnings FROM mart.kpi_results WHERE tenant_id = %s ORDER BY period_label, kpi_order",
        (tenant,),
    ).fetchall()
    out = [f"# KPI results — {tenant} (synthetic data, not real performance)", "",
           "SQL values come from `mart.kpi_results`; expected values from `rie/oracle.py` (an independent Python calculation over the fixtures).", ""]
    period = None
    for (pl, order, name, val, unit, ccy, basis, srcs, model, comp, cov, warns) in rows:
        if pl != period:
            period = pl
            out += ["", f"## {pl}", "",
                    "| # | KPI | SQL value | Expected | Match | Unit | Currency | date_basis | source | model | completeness | join_coverage | warnings |",
                    "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        e = exp[(pl, name)]
        ok = (val is None and e["value"] is None) or (val is not None and e["value"] is not None and abs(Decimal(val) - Decimal(e["value"])) <= Decimal("0.0001"))
        basis = basis.replace("|", "\\|")
        out.append(f"| {order} | {name} | {fmt(val)} | {fmt(e['value'])} | {'✅' if ok else '❌'} | {unit} | {ccy or ''} | {basis} | "
                   f"{','.join(srcs)} | {model or ''} | {comp} | {'' if cov is None else cov} | {'<br>'.join(warns)} |")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path
