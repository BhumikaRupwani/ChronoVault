# Local development

Requirements: Node.js 24+, Python 3.12+, npm.

```bash
npm ci
cd frontend && npm ci && npm run build && cd ..
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
npm run compile
./scripts/dev-local.sh
```

Open http://127.0.0.1:8200. The development server and blockchain listen only on localhost. Create a test account and a test capsule with a future unlock date.

The script creates a persistent **local development** blockchain database and encryption key under .chain (ignored by Git), a persistent SQLite database and stores the contract address. Do not delete those files if you need existing test capsules. Do not use the unlocked node accounts on any public chain. The node and API bind to localhost. For PostgreSQL, set DATABASE_URL to a private PostgreSQL connection string and install psycopg. PostgreSQL API coverage is configured as a separate CI job; the local browser and chain integration tests use SQLite.

For an unanchored, local-only vault set CHRONO_ENCRYPTION_KEY and start `python -m uvicorn backend.main:app --host 127.0.0.1 --port 8200`. The UI and API explicitly distinguish unanchored capsules from anchored ones.

### Local development wallet (optional)

The public MetaMask warning is under review. Do not bypass security warnings or approve any public testnet transaction. The automated wallet fixture is the recommended way to demonstrate blockchain functionality until that review is complete.

1. Start the local development script and open the app at http://127.0.0.1:8200.
2. In MetaMask or another compatible injected wallet, add a local network with RPC http://127.0.0.1:8545 and chain ID 31337. Use a dedicated **development-only** account with local test funds (never a wallet holding real funds).
3. After signing into ChronoVault, choose Connect wallet. Read and approve the ownership challenge (a signature, not a transfer). A wallet is linked to a single account; replacement and unlinking are not supported in V0.2.
4. Create a future capsule with the wallet checkbox selected. The service stores an encrypted draft; review and authorize the zero-value contract transaction in the wallet. A draft is sealed only after receipt and registry verification. If rejected or pending, resume the encrypted draft and confirm its transaction hash when available.
5. The service's existing login, access controls and encryption remain in place. The server never receives a wallet seed phrase or private key. A local-chain record is not a public testnet receipt.

The integration test simulates the injected EIP-1193 provider against a real disposable local EVM chain; a manual test with the MetaMask extension itself remains outstanding.

## Tests

```bash
npm run test:contract
pip install httpx playwright
python -m playwright install chromium
python -m unittest discover -s tests -p test_api.py -q
./scripts/integration-test.sh
```

The integration test uses a disposable SQLite database, a separate localhost chain and fictional accounts. It tests registration, capsule creation, encrypted storage, cross-account privacy, early denial, chain receipt verification, time release, tamper detection, wallet signature replay/expiry and wrong signer, wrong-chain rejection, pending-draft recovery, attachment count/size/type limits, recipient authorization, byte-identical downloads after release, metadata tamper denial, legacy decryption and mobile rendering. Never use a real account or public blockchain for these tests.


## Account recovery

Signed-in users can open Account settings, re-enter their password, and generate a 256-bit random recovery code. Store it privately: ChronoVault only stores its SHA-256 digest. Generating another invalidates the old code. The login screen accepts the saved code, account email and a new password; a successful reset consumes the code and revokes every active session. Password changes likewise revoke sessions and recovery codes. Capsule encryption and account IDs are unchanged. No email provider is used, and a forgotten password cannot be reset without a previously saved code.

The vault now supports a file-only filter and sorting by creation date, release date or title.
