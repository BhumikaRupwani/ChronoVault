# ChronoVault

**Preserve today. Unlock tomorrow.**

ChronoVault is an independently implemented blockchain-based digital time capsule portfolio project. It combines an encrypted, account-private text vault with an immutable Solidity registry.

## V0.1 working scope
- Register, sign in and sign out; privately list, create, verify and open text capsules.
- Responsive React TypeScript dashboard with countdowns, filters and authenticated capsule details.
- FastAPI backend, SQLite for development and PostgreSQL-compatible schema.
- Fernet authenticated encryption; SHA-256 commitment of the encrypted bytes.
- Solidity registry on a local EVM development chain (chain ID 31337), real seal transactions and immutable release timestamps.
- The API denies access before the selected time, checks ciphertext integrity and, for anchored capsules, requires a matching chain record and blockchain-time authorization before release.

The local chain uses a **custodial development signer**, not a user-controlled wallet. The server has the decryption key; neither a blockchain nor a smart contract can keep a public on-chain secret confidential. This is a **trusted-service prototype**, not trustless cryptographic timed release. Do not use it for sensitive or irreplaceable data. Titles and account information are not encrypted at rest. No real cryptocurrency is required or accepted.

## Quick start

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

Open http://127.0.0.1:8200. Create a test account and a test capsule with a future unlock date.

The script creates a persistent **local development** blockchain database and encryption key under .chain (ignored by Git), a persistent SQLite database and stores the contract address. Do not delete those files if you need existing test capsules. Do not use the unlocked node accounts on any public chain. The node and API bind to localhost. For PostgreSQL, set DATABASE_URL to a private PostgreSQL connection string and install psycopg. PostgreSQL compatibility is not yet verified by integration tests.

For an unanchored, local-only vault set CHRONO_ENCRYPTION_KEY and start `python -m uvicorn backend.main:app --host 127.0.0.1 --port 8200`. The UI and API explicitly distinguish unanchored capsules from anchored ones.

## Architecture

```mermaid
flowchart LR
 A[Account holder] --> UI[React TypeScript dashboard]
 UI -->|Authenticated REST| API[FastAPI]
 API -->|Authenticated encryption| DB[(SQLite / PostgreSQL)]
 API -->|Local RPC via ethers| C[Solidity registry]
 C -->|Commitment, unlock timestamp, receipt| API
```

1. Client sends the title, private message and future time to the authorized service.
2. The service encrypts the message, computes its SHA-256 ciphertext commitment and, if configured, sends a real local-chain transaction.
3. The contract stores only a random identifier, commitment, unlock timestamp and registrar. It rejects duplicate identifiers and past dates.
4. The owner can verify the ciphertext and its receipt before unlock. Open is authorized only after the service clock and blockchain clock both permit access.
5. The service decrypts the authenticated ciphertext and returns it only to the authenticated owner. Another account cannot access the capsule.

The development service holds the key and acts as the registry signer. A malicious administrator with the key can decrypt early, so this does not provide trustless time-lock encryption. Local-chain records are not independent or permanent public blockchain proof, and a local chain reset invalidates its old receipts. A failed database write after a successful chain transaction can leave an orphan on-chain commitment. The prototype stores text only; files, recipient sharing and MetaMask are future work.

## Tests

```bash
npm run test:contract
pip install httpx playwright
python -m playwright install chromium
python -m unittest discover -s tests -p test_api.py -q
./scripts/integration-test.sh
```

The integration test uses a disposable SQLite database, a separate localhost chain and fictional accounts. It tests registration, capsule creation, encrypted storage, cross-account privacy, early denial, chain receipt verification, time release, tamper detection and mobile rendering. Never use a real account or public blockchain for these tests.

## Roadmap

- V0.2: User-controlled wallet binding and a testnet-compatible registry integration; PostgreSQL regression tests.
- V0.3: Encrypted file uploads, recipient access policy, recovery and key-management design.
- V0.4: Notifications, transaction history, abuse prevention, accessibility and deployment hardening.
- V1.0: Portfolio demo and release verification. Independent security review before handling sensitive data.

No original group-project code or assets are used.
