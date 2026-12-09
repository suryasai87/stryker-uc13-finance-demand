"""Read-only Lakebase query as the local deployer (databricks_superuser); token minted per run, never printed."""
import json, subprocess, sys

import psycopg
from psycopg.rows import dict_row

P = "fevm-serverless-stable-bico5u"
EP = "projects/stryker-demo/branches/production/endpoints/primary"


def connect():
    ep = json.loads(subprocess.run(["databricks", "postgres", "get-endpoint", EP, "--profile", P, "-o", "json"], capture_output=True, text=True, check=True).stdout)
    host = ep["status"]["hosts"]["host"]
    tok = json.loads(subprocess.run(["databricks", "postgres", "generate-database-credential", EP, "--profile", P, "-o", "json"],
                                    capture_output=True, text=True, check=True).stdout)["token"]
    user = json.loads(subprocess.run(["databricks", "current-user", "me", "--profile", P, "-o", "json"], capture_output=True, text=True, check=True).stdout)["userName"]
    ip = [x for x in subprocess.run(["dig", "+short", host], capture_output=True, text=True).stdout.split() if x[0].isdigit()]
    return psycopg.connect(host=host, hostaddr=ip[-1] if ip else None, dbname="databricks_postgres", user=user, password=tok, sslmode="require",
                           row_factory=dict_row, autocommit=True)


def query(sql, params=None):
    with connect() as c:
        return c.execute(sql, params or []).fetchall()


if __name__ == "__main__":
    for r in query(sys.argv[1]):
        print(" | ".join(str(v) for v in r.values()))
