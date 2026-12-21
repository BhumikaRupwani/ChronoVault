# ChronoVault

**Preserve today. Unlock tomorrow.**

ChronoVault is an independently implemented blockchain-based digital time capsule portfolio project. It combines an encrypted, account-private text vault with an immutable Solidity registry.

## Capsule organization and export

- Custom relative release durations accept whole seconds, minutes, hours or days (up to 365 days). The server still enforces the network-specific minimum.
- After release, PNG, JPEG and WebP attachments can be previewed on demand with a temporary browser object URL. PDFs remain downloads; no external file preview services are used.
- Search, filter and sort capsule titles. Set a private category or favorite from capsule details; these account-specific preferences never modify the encrypted capsule or on-chain commitment, and shared recipients have independent labels.
- Scheduled release countdowns update every second and show elapsed time. The browser clock is informational; the server and optional blockchain still enforce the actual release.
- After a successful release, download the complete capsule as a ZIP containing the message, receipt metadata and any attachments. The archive is decrypted, so store it securely. ZIP access performs the same authorization, integrity and release checks as individual attachments.
- Email notifications are not configured; in-app notifications and calendar reminders remain available. Hosted preview limits still apply.

## V0.9 working scope
- Register, sign in and sign out; privately list, create, verify and open capsules with encrypted text and attachments.
- Responsive React TypeScript dashboard with countdowns, filters and authenticated capsule details.
- FastAPI backend, SQLite for development and PostgreSQL-compatible schema.
- Fernet authenticated encryption; SHA-256 commitment of the encrypted bytes. Capsule envelope includes message, attachment bytes/filenames, owner, recipient and unlock timestamp.
- Optional registered recipient: sender and recipient can independently verify the sealed capsule and open it only after release.
- Up to three PDF, JPEG, PNG or WEBP attachments (2 MiB per file, 5 MiB combined). Private, authenticated downloads are permitted only after unlock.
- Solidity registry on a local EVM development chain (chain ID 31337), real seal transactions and immutable release timestamps.
- The API denies access before the selected time, checks ciphertext integrity and, for anchored capsules, requires a matching chain record and blockchain-time authorization before release.

V0.2 supports verified, user-controlled local wallets as well as the original optional **custodial development signer**. Wallet ownership is checked through a single-use, five-minute EIP-191 signed challenge bound to an authenticated account. Wallet-created capsules require a confirmed transaction from the linked wallet, matching the registry, commitment and release time. The server has the decryption key; neither a blockchain nor a smart contract can keep a public on-chain secret confidential. This is a **trusted-service prototype**, not trustless cryptographic timed release. Do not use it for sensitive or irreplaceable data. Titles, release timestamps, recipient IDs, attachment counts and account information are stored as database metadata; the V0.3 sealed envelope also cryptographically binds these capsule fields. Message and attachment bytes/filenames are encrypted. No real cryptocurrency is required or accepted.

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

The script creates a persistent **local development** blockchain database and encryption key under .chain (ignored by Git), a persistent SQLite database and stores the contract address. Do not delete those files if you need existing test capsules. Do not use the unlocked node accounts on any public chain. The node and API bind to localhost. For PostgreSQL, set DATABASE_URL to a private PostgreSQL connection string and install psycopg. PostgreSQL API coverage is configured as a separate CI job; the local browser and chain integration tests use SQLite.

For an unanchored, local-only vault set CHRONO_ENCRYPTION_KEY and start `python -m uvicorn backend.main:app --host 127.0.0.1 --port 8200`. The UI and API explicitly distinguish unanchored capsules from anchored ones.

### Connect MetaMask (local development only)

1. Start the local development script and open the app at http://127.0.0.1:8200.
2. In MetaMask or another compatible injected wallet, add a local network with RPC http://127.0.0.1:8545 and chain ID 31337. Use a dedicated **development-only** account with local test funds (never a wallet holding real funds).
3. After signing into ChronoVault, choose Connect wallet. Read and approve the ownership challenge (a signature, not a transfer). A wallet is linked to a single account; replacement and unlinking are not supported in V0.2.
4. Create a future capsule with the wallet checkbox selected. The service stores an encrypted draft; review and authorize the zero-value contract transaction in the wallet. A draft is sealed only after receipt and registry verification. If rejected or pending, resume the encrypted draft and confirm its transaction hash when available.
5. The service's existing login, access controls and encryption remain in place. The server never receives a wallet seed phrase or private key. A local-chain record is not a public testnet receipt.

The integration test simulates the injected EIP-1193 provider against a real disposable local EVM chain; a manual test with the MetaMask extension itself remains outstanding.

## Architecture

```mermaid
flowchart LR
 A[Account holder] --> UI[React TypeScript dashboard]
 UI -->|Authenticated REST| API[FastAPI]
 API -->|Authenticated encryption| DB[(SQLite / PostgreSQL)]
 API -->|Local RPC via ethers| C[Solidity registry]
 C -->|Commitment, unlock timestamp, receipt| API
```

1. Client sends the title, private message, optional attachments and recipient account email, and future time to the authorized service. Recipient must already be registered and must be different from the sender.
2. The service encrypts the complete versioned payload (including attachment bytes, filenames and recipient ID), computes its SHA-256 ciphertext commitment and, if configured, sends a real local-chain transaction.
3. The contract stores only a random identifier, commitment, unlock timestamp and registrar. It rejects duplicate identifiers and past dates.
4. The owner can verify the ciphertext and its receipt before unlock. Open is authorized only after the service clock and blockchain clock both permit access.
5. The service decrypts the authenticated ciphertext only after the release checks, verifies that the encrypted owner/recipient ID, title and timestamp match the database metadata, and returns content only to the sender or the selected recipient. All other accounts are denied; files are returned as authenticated downloads with no-store headers.

The development service holds the encryption key. Service-sealed capsules use its development signer; wallet-sealed capsules use the verified wallet, with the registrar stored per capsule. A malicious administrator with the key can decrypt early, so this does not provide trustless time-lock encryption. Local-chain records are not independent or permanent public blockchain proof, and a local chain reset invalidates its old receipts. A failed database write after a successful chain transaction can leave an orphan on-chain commitment. Wallet signing is supported on the local development network and optionally Sepolia testnet; the hosted deployment starts unanchored. The V0.3 encrypted envelope does not change existing V0.1/V0.2 ciphertext or commitments: additive schema migration preserves their original decryption format. Attachments are checked for allowed extensions, file headers and sizes but are not malware-scanned. Recipients can see the capsule title, number of attachments and release date before unlock; not attachment filenames or contents. Sharing is fixed at sealing; recipient account verification/recovery and revocation policies remain future work.

## V0.4 activity and public-demo preparation

Notifications are generated when an authenticated user fetches their activity feed. They cover sealing, receiving a capsule, and reaching its scheduled release time. The UI refreshes the feed every 30 seconds while signed in. Read status is persisted per account; these are in-app reminders, not email or background push notifications. A release reminder does not attest that a blockchain check succeeded. Transaction history contains only stored anchored capsule receipts visible to their owner or registered recipient; use Verify integrity for a live local-chain check.

The Dockerfile prepares a single FastAPI/React public-demo container. It requires private PostgreSQL via `DATABASE_URL` and a stable `CHRONO_ENCRYPTION_SECRET` of at least 32 randomly generated characters (or an existing valid Fernet `CHRONO_ENCRYPTION_KEY`). Never rotate or lose this key without migrating and backing up encrypted data. The public demonstration refuses local-chain configuration. Wallet linking is disabled unless Sepolia is configured. Its default mode is explicitly unanchored and must use fictional data only. No real wallet funds or sensitive content should be supplied. The public demo requires fictional email addresses ending in .test or .invalid, accepts up to three PDF/JPEG/PNG/WebP files with a 1 MiB combined limit (text optional), limits registration and API request rates, and caps accounts at 100, capsules at 300 overall and five per account. These are modest resource protections, not comprehensive abuse prevention; rate limits are per process and reset on restart. Production disables API documentation and external scripts. The local version retains all existing blockchain and attachment features.

## Deploy the public preview on Render

For the existing live deployment, keep the current Neon connection string, encryption secret, region and free web service configuration unchanged. Use a manual Docker web service with private environment variables: `DATABASE_URL` (Neon PostgreSQL connection string), `CHRONO_ENCRYPTION_SECRET` (stable random value of at least 32 characters), and `ENVIRONMENT=production`. Do not apply the Blueprint below if using Neon; it would attempt to create an additional Render database.

The root `render.yaml` specifies a free Docker web service and a separate free PostgreSQL database with external DB access disabled. Render generates the encryption secret; no credentials are committed. The service checks PostgreSQL health before reporting readiness and future deploys wait for passing GitHub checks.

1. Sign in to your own Render account, select an appropriate workspace and use **New → Blueprint** with the ChronoVault repository and `main` branch.
2. Review both compute plans: they must be **Free**. If the workspace already has a free database (for example RentEase), stop, and use a separate eligible workspace if available; do not upgrade, delete or reuse another project's database. Check billing limits before applying.
3. Apply the Blueprint, wait for the health check, and open the actual service URL displayed by Render. Do not enter real names, email addresses, private files, or sensitive messages. Accounts are not verified by email. Save a one-time recovery code from Account settings before losing account access.
4. Verify with fictional addresses (e.g. `demo@example.test`) and a future unlock date. Test sealing, early access denial and opening after release. The default public demo is not connected to a blockchain. For actual local blockchain receipts and larger attachments (5 MiB combined), follow Quick start instead.

Free Render services may sleep after inactivity; free PostgreSQL expires 30 days after creation and is not intended for durable storage. See [Render free service limits](https://render.com/docs/free). Do not rely on this demo for actual long-term memories. The hosted version uses a separate Neon PostgreSQL database and is available at [ChronoVault](https://chronovault-bhumika.onrender.com). V0.5 passed live registration, login, creation, time-lock, integrity, and notification checks. Hosted storage remains quota-limited; avoid sensitive or irreplaceable files.

## Account recovery

Signed-in users can open Account settings, re-enter their password, and generate a 256-bit random recovery code. Store it privately: ChronoVault only stores its SHA-256 digest. Generating another invalidates the old code. The login screen accepts the saved code, account email and a new password; a successful reset consumes the code and revokes every active session. Password changes likewise revoke sessions and recovery codes. Capsule encryption and account IDs are unchanged. No email provider is used, and a forgotten password cannot be reset without a previously saved code.

The vault now supports a file-only filter and sorting by creation date, release date or title.

## Tests

```bash
npm run test:contract
pip install httpx playwright
python -m playwright install chromium
python -m unittest discover -s tests -p test_api.py -q
./scripts/integration-test.sh
```

The integration test uses a disposable SQLite database, a separate localhost chain and fictional accounts. It tests registration, capsule creation, encrypted storage, cross-account privacy, early denial, chain receipt verification, time release, tamper detection, wallet signature replay/expiry and wrong signer, wrong-chain rejection, pending-draft recovery, attachment count/size/type limits, recipient authorization, byte-identical downloads after release, metadata tamper denial, legacy decryption and mobile rendering. Never use a real account or public blockchain for these tests.

## Roadmap

- V0.2: Local wallet binding, user-signed local-chain transactions, receipt verification, pending-draft recovery and PostgreSQL API CI.
- V0.9: Optional Sepolia configuration; manual public testnet and MetaMask extension verification still pending.
- V0.3: Encrypted file uploads, registered recipient sharing, authenticated post-unlock download, and legacy format compatibility.
- Later: recovery and stronger key-management design.
- V0.4: Private in-app notifications, read status, stored blockchain receipt history, and a public-demo container definition.
- V0.5: Public-demo limits, security headers, PostgreSQL health check, Render Blueprint and container smoke-test CI.
- V0.6: Hosted encrypted attachments, file-only capsules, quick release date choices, downloadable calendar reminders and byte limits; local attachment and blockchain functionality retained.
- V0.7: One-time recovery codes, password changes and session revocation, file filters and sorting.
- V0.8: Explicit local calendar date, hours, minutes, seconds and AM/PM; server-resolved countdowns from 10 seconds in hosted/unanchored mode and at least 60 seconds in local-chain mode.
- Later: verified email and delivery, accessibility review, rate limiting beyond a single instance, independent security review.
- V1.0: Portfolio demo and release verification. Independent security review before handling sensitive data.

No original group-project code or assets are used.


## V0.9: Optional Sepolia testnet deployment

The normal hosted preview keeps working without blockchain configuration. No existing capsule is migrated or retroactively anchored. The new registry supports sender-scoped commitments on Sepolia, preventing another wallet from preempting a capsule ID. A user-signed zero-value testnet transaction uses test ETH for gas. Only the random capsule ID, ciphertext hash, release time and registering wallet are public; metadata and encrypted files remain in the off-chain vault. This is not a trustless time-release system.

1. Install a trusted browser wallet such as MetaMask, create a **dedicated test-only account**, enable Sepolia (chain ID 11155111), and obtain free Sepolia test ETH from a faucet. Never purchase test ETH, import a real wallet, or share a recovery phrase.
2. In the updated hosted site, open **Integrity & time locks > Developer setup: Sepolia registry**, click **Deploy testnet registry**, inspect the network and zero-value deployment, and sign only if the wallet shows Sepolia. Click **Check deployment** once mined. The site checks the runtime bytecode against the compiled registry artifact.
3. The service owner must add these environment variables to the existing Render web service (maintain the existing database and encryption secrets unchanged):
   - `CHRONO_CHAIN_MODE=sepolia`
   - `CHRONO_CONTRACT_ADDRESS`: verified deployment address
   - `CHRONO_SEPOLIA_RPC_URL`: trusted HTTPS Sepolia RPC endpoint (free tier is sufficient for testing)
   - `CHRONO_PUBLIC_ORIGIN=https://chronovault-bhumika.onrender.com`
4. Save and deploy. The health endpoint reports configured chain mode, not an independently verified RPC connection. Sign in with a fictional test account, connect the dedicated wallet and seal a capsule with at least five minutes until release. After two confirmations, use **Confirm transaction**, **Verify integrity**, and the Sepolia Etherscan link. Open after the server and blockchain clocks reach the release timestamp. A short unanchored capsule remains optional.
5. Preserve the same registry, database and encryption key to retain access to anchored capsules. Disabling or changing the registry will make old anchored capsules unavailable until its original configuration is restored; it does not bypass the lock.

The automated `npm run test:contract` suite exercises Sepolia-specific code on a disposable local EVM with chain ID 11155111, including wrong-chain and runtime mismatch rejection, wallet-only signing, sender scoping, two confirmations and time-lock enforcement. Actual public Sepolia deployment and browser-extension signing require a human wallet approval and have not been performed. Pending drafts count toward hosted capsule quotas, including rejected or unconfirmed transactions. Free hosting and testnet availability are not guaranteed; use fictional data only.
