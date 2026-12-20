#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .chain
chmod 700 .chain
if [ ! -s .chain/encryption-key ]; then
  (umask 077; python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())' > .chain/encryption-key)
fi
export CHRONO_ENCRYPTION_KEY="$(cat .chain/encryption-key)"
export CHRONO_RPC_URL=http://127.0.0.1:8545
export DATABASE_URL="${DATABASE_URL:-sqlite:///chronovault.db}"
pids=()
cleanup(){ for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done; }
trap cleanup EXIT
./node_modules/.bin/ganache --server.host 127.0.0.1 --server.port 8545 --chain.chainId 31337 --database.dbPath .chain/evm --wallet.deterministic --miner.blockTime 1 --logging.quiet >.chain/node.log 2>&1 &
pids+=($!)
for i in {1..80}; do
  if curl -fsS -X POST "$CHRONO_RPC_URL" -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","method":"eth_chainId","params":[],"id":1}' >/dev/null 2>&1; then break; fi
  sleep .2
done
npm run compile
if [ ! -s .chain/contract-address ]; then
  node scripts/chain.mjs deploy | python -c 'import json,sys; print(json.load(sys.stdin)["address"])' > .chain/contract-address
fi
export CHRONO_CONTRACT_ADDRESS="$(cat .chain/contract-address)"
echo "ChronoVault local vault: http://127.0.0.1:8200"
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8200
