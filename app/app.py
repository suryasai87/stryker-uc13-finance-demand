"""Databricks App entry point: binds the platform-injected port (DATABRICKS_APP_PORT)."""
import logging
import os

import uvicorn

from uc13.server import create_app

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("DATABRICKS_APP_PORT", "8000")), log_level="info", workers=1)
