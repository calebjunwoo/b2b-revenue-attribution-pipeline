"""python -m rie.cli all        # migrate + load + transform (tenant1, tenant2) + KPI 보고서
python -m rie.cli report     # reports/kpi_results_tenant1.md 다시 쓰기"""
import sys

from rie.config import ROOT
from rie.db import connect
from rie.load import load_tenant
from rie.migrate import apply_migrations
from rie.report import write_report
from rie.transform import build_tenant

TENANT_LIST = ["tenant1", "tenant2"]


def main(argv=None):
    cmd = (argv or sys.argv[1:] or ["all"])[0]
    with connect() as conn:
        if cmd in ("all", "migrate"):
            print("migrations applied:", apply_migrations(conn) or "none (up to date)")
        if cmd in ("all", "load"):
            for t in TENANT_LIST:
                print(t, "rows inserted:", load_tenant(conn, t))
        if cmd in ("all", "build"):
            for t in TENANT_LIST:
                build_tenant(conn, t, run_id="cli")
                print(t, "built")
        if cmd in ("all", "report"):
            path = write_report(conn, "tenant1", ROOT / "reports" / "kpi_results_tenant1.md")
            print("report:", path)


if __name__ == "__main__":
    main()
