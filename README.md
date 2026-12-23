# ChronoVault

**Preserve today. Unlock tomorrow.**

A full-stack digital time capsule application that lets users seal a message or files for a scheduled future release. It combines encrypted off-chain storage and an optional Solidity commitment registry with account-private access controls.

[Live hosted preview](https://chronovault-bhumika.onrender.com) · [Architecture](docs/architecture.md) · [Local setup](docs/development.md) · [Testing](docs/testing.md) · [Deployment](docs/deployment.md)

> **Live status:** The hosted preview is deployed in off-chain mode on Render with Neon PostgreSQL. The MetaMask security-warning review for this domain (#325105) was closed as resolved on 21 December 2026. The optional blockchain registry is verified on isolated development chains; public Sepolia activation and live MetaMask transaction verification are the next steps. Use fictional accounts and non-sensitive files only — this is not a production-secure, trustless or guaranteed long-term vault.
>
> [ChronoVault dashboard showing fictional capsules and local development-chain receipts](docs/screenshots/dashboard.png)

*Actual local integration-test screenshot, using fictional capsule data and a disposable development wallet. It does not show a live public blockchain deployment.* [Mobile screenshot](docs/screenshots/mobile.png).

## Features

| Module | Description |
| --- | --- |
| Digital vault | Seal messages, photos and PDF files with explicit AM/PM dates or custom countdowns. |
| Release controls | Server-enforced release, ciphertext integrity verification and additional chain-time checks for anchored records. |
| Capsule management | Private categories, favorites, search, filters, sorting and live countdown progress. |
| Shared capsules | A registered recipient can access the same sealed content after release. |
| Files and portability | Post-release image previews, authenticated file downloads, ZIP exports and calendar reminders. |
| Account management | Registration, login, revocable sessions, password changes and single-use recovery codes. |
| Activity | In-app sealing, receiving and release notifications, plus anchored receipt history. |
| Blockchain | Solidity registry, wallet ownership challenges, independently validated calldata and receipt verification in local tests. |

## Technology stack

| Layer | Technology |
| --- | --- |
| Frontend | React, TypeScript, Vite, Lucide icons |
| Backend | Python, FastAPI, Pydantic |
| Persistence | PostgreSQL (hosted), SQLite (local development) |
| Security | Fernet authenticated encryption, SHA-256 ciphertext commitments, hashed credentials and revocable sessions |
| Blockchain | Solidity, ethers.js, Ganache local EVM, optional Sepolia adapter |
| Delivery | Docker, Render, Neon, GitHub Actions, Playwright |

## Architecture

```mermaid
flowchart LR
 U[User] --> UI[React dashboard]
 UI -->|Authenticated REST| API[FastAPI]
 API -->|Encrypt and store| DB[(PostgreSQL / SQLite)]
 API -. Optional anchored mode .-> EVM[Solidity commitment registry]
 EVM -. Commitment and release time .-> API
```

When a capsule is sealed, the service encrypts the message and file contents with Fernet, then calculates the SHA-256 digest of the encrypted envelope. In anchored mode the registry records that digest, random capsule identifier, release timestamp and registrar. The service enforces access and release checks before returning any plaintext or attachments. The server controls the encryption key; this is a trusted-service prototype rather than trustless timed encryption.

Read [the architecture and security boundaries](docs/architecture.md) for the release flow, data model and limitations.

## Run locally

Requirements: Node.js 24+, Python 3.12+, npm.

```bash
git clone https://github.com/BhumikaRupwani/ChronoVault.git
cd ChronoVault
npm ci
cd frontend && npm ci && npm run build && cd ..
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
./scripts/dev-local.sh
```

Open http://127.0.0.1:8200. The script starts a localhost development EVM and FastAPI service using a persistent local test database and encryption key. For Windows, use Git Bash or WSL and the appropriate virtual environment activation command. See [local development](docs/development.md) for unanchored mode and test commands.

Never use the deterministic development accounts on a public network or enter real wallet keys, credentials or personal documents.

## Verification

The hosted preview passed a live smoke test on 21 December 2026 using one fictional account, a generated 40×40 PNG, and a 45-second capsule. The test observed early UI locking, successful release, local SHA-256 integrity verification, preview rendering and byte-for-byte ZIP content validation, saved organization preferences, notifications, persistence and sign-out.

GitHub Actions runs frontend builds, Python API tests, isolated contract and browser integration tests, PostgreSQL coverage and a container smoke test. [See test coverage and limits](docs/testing.md) · [View GitHub Actions](https://github.com/BhumikaRupwani/ChronoVault/actions).

## Current scope and roadmap

- **Working:** hosted off-chain demonstration, local EVM and simulated injected-wallet tests, secure release controls and capsule management.
- **Pending:** public Sepolia deployment and actual MetaMask extension transaction verification; email delivery and email verification.
- **Before real use:** independent security review, stronger key management, verified accounts, abuse protections, backup/retention policies and accessibility review.

The project is an independent reimplementation inspired by a prior academic time-capsule concept; no original group-project source or assets are used. See [release history](docs/history.md) and [portfolio notes](docs/portfolio.md).
