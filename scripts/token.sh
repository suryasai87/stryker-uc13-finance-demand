#!/bin/sh
# Bearer for the deployed app (app proxies reject PATs): OAuth profile token. Never printed.
databricks auth token --profile fevm-serverless-stable-bico5u-oauth -o json | python3 -c "import json,sys;print(json.load(sys.stdin)['access_token'])"
