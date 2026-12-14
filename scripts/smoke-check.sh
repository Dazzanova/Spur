#!/bin/sh
set -eu

api_url="${API_BASE_URL:-http://localhost:8000}"
gateway_url="${GATEWAY_URL:-http://localhost:8080}"

curl -fsS "${api_url}/health/ready" >/dev/null
curl -fsS -X POST "${gateway_url}/checkout" \
  -H 'content-type: application/json' \
  -d '{"order_id":"smoke-check","sku":"demo-item","quantity":1,"amount":12.5}' \
  | python3 -c 'import json, sys; result = json.load(sys.stdin); assert result["status"] == "confirmed"; assert result["payment"]["status"] == "approved"; assert result["inventory"]["status"] == "reserved"'
printf '%s\n' 'Backend readiness and simulator checkout flow passed.'
