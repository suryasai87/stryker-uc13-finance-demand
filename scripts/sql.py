"""Run a SQL statement on the warehouse and print rows (local helper)."""
import sys, time
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState
w = WorkspaceClient(profile="fevm-serverless-stable-bico5u")
r = w.statement_execution.execute_statement(warehouse_id="caa78c73ee203340", statement=sys.argv[1], wait_timeout="50s")
while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
    time.sleep(2); r = w.statement_execution.get_statement(r.statement_id)
if r.status.state != StatementState.SUCCEEDED:
    print("FAILED", r.status.error.message if r.status.error else r.status.state); sys.exit(1)
cols = [c.name for c in r.manifest.schema.columns]
print(" | ".join(cols))
for row in (r.result.data_array or []): print(" | ".join(str(x) for x in row))
