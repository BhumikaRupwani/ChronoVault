#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
tmp="$(mktemp -d)"
pids=()
cleanup(){ for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done; rm -rf "$tmp"; }
trap cleanup EXIT
export CHRONO_RPC_URL=http://127.0.0.1:18545
./node_modules/.bin/ganache --server.host 127.0.0.1 --server.port 18545 --chain.chainId 31337 --logging.quiet >"$tmp/node.log" 2>&1 &
pids+=($!)
for i in {1..50}; do if curl -fsS -X POST "$CHRONO_RPC_URL" -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","method":"eth_chainId","params":[],"id":1}' >/dev/null 2>&1; then break; fi; sleep .2; done
npm run compile
export CHRONO_CONTRACT_ADDRESS="$(node scripts/chain.mjs deploy | python -c 'import json,sys; print(json.load(sys.stdin)["address"])')"
snapshot="$(curl -fsS -X POST "$CHRONO_RPC_URL" -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","method":"evm_snapshot","params":[],"id":1}' | python -c 'import json,sys; print(json.load(sys.stdin)["result"])')"
python -m unittest discover -s tests -p test_api.py -q
curl -fsS -X POST "$CHRONO_RPC_URL" -H 'Content-Type: application/json' -d "{\"jsonrpc\":\"2.0\",\"method\":\"evm_revert\",\"params\":[\"$snapshot\"],\"id\":1}" >/dev/null
export DATABASE_URL="sqlite:///$tmp/browser.db"
export CHRONO_ENCRYPTION_KEY="$(python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8200 >"$tmp/api.log" 2>&1 &
pids+=($!)
for i in {1..50}; do if curl -fsS http://127.0.0.1:8200/api/v1/health >/dev/null 2>&1; then break; fi; sleep .2; done
python tests/browser_smoke.py
