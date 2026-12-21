# Architecture and trust boundaries

```mermaid
flowchart LR
 A[Account holder] --> UI[React TypeScript dashboard]
 UI -->|Authenticated REST| API[FastAPI]
 API -->|Authenticated encryption| DB[(SQLite / PostgreSQL)]
 API -->|Optional EVM RPC via ethers| C[Solidity registry]
 C -->|Commitment, unlock timestamp, receipt| API
```

1. Client sends the title, private message, optional attachments and recipient account email, and future time to the authorized service. Recipient must already be registered and must be different from the sender.
2. The service encrypts the complete versioned payload (including attachment bytes, filenames and recipient ID), computes its SHA-256 ciphertext commitment and, if configured, sends a real local-chain transaction.
3. The contract stores only a random identifier, commitment, unlock timestamp and registrar. It rejects duplicate identifiers and past dates.
4. The owner can verify the ciphertext and its receipt before unlock. For anchored capsules, open is authorized only after the service clock and blockchain clock both permit access. In unanchored mode the service clock and integrity checks apply.
5. The service decrypts the authenticated ciphertext only after the release checks, verifies that the encrypted owner/recipient ID, title and timestamp match the database metadata, and returns content only to the sender or the selected recipient. All other accounts are denied; files are returned as authenticated downloads with no-store headers.

The development service holds the encryption key. Service-sealed capsules use its development signer; wallet-sealed capsules use the verified wallet, with the registrar stored per capsule. A malicious administrator with the key can decrypt early, so this does not provide trustless time-lock encryption. Local-chain records are not independent or permanent public blockchain proof, and a local chain reset invalidates its old receipts. A failed database write after a successful chain transaction can leave an orphan on-chain commitment. Wallet signing is supported on the local development network and optionally Sepolia testnet; the hosted deployment starts unanchored. The V0.3 encrypted envelope does not change existing V0.1/V0.2 ciphertext or commitments: additive schema migration preserves their original decryption format. Attachments are checked for allowed extensions, file headers and sizes but are not malware-scanned. Recipients can see the capsule title, number of attachments and release date before unlock; not attachment filenames or contents. Sharing is fixed at sealing; recipient account verification/recovery and revocation policies remain future work.


## Release decision

```mermaid
flowchart TD
 A[Authenticated open or download request] --> B{Owner or registered recipient?}
 B -- No --> X[404]
 B -- Yes --> C{Scheduled time reached?}
 C -- No --> Y[423 locked]
 C -- Yes --> D{Ciphertext hash matches?}
 D -- No --> Z[409 integrity error]
 D -- Yes --> E{Anchored capsule?}
 E -- Yes --> F{Configured registry matches and chain time permits?}
 F -- No --> R[Deny release]
 F -- Yes --> G[Decrypt authenticated envelope]
 E -- No --> G
 G --> H{Bound metadata and authorization match?}
 H -- No --> Z
 H -- Yes --> I[Return message or requested attachment]
```

The UI countdown is informational. Direct message, image, attachment and ZIP endpoints reuse the server release checks. ZIP files contain plaintext and must be stored securely. Images are previewed only on request after release; PDFs are downloaded rather than embedded.

## Data model and boundaries

| Record | Purpose |
| --- | --- |
| users, sessions, recovery_codes | Account credentials, revocable sessions and hashed single-use recovery codes |
| capsules | Owner/recipient metadata, encrypted envelope, release timestamp, commitment and optional receipt |
| capsule_preferences | Per-viewer category and favorite; separate from sealed content |
| notifications | Per-account sealing, receipt and scheduled-release activity |
| wallet_links, wallet_challenges, wallet_drafts | Linked wallet, short-lived ownership challenge and unconfirmed encrypted draft |

Account credentials use salted password hashing; the server stores session token digests. Capsule titles and other visible metadata are not encrypted at rest by the application, whereas private messages and file contents/filenames are encrypted. An account-level secret or wallet seed is not used as the capsule encryption key. The service holds the Fernet key.

## Security limitations

- The host is a trusted-service prototype, not trustless cryptographic time-lock encryption or end-to-end encryption.
- A privileged server operator holding the key could decrypt early; key loss prevents recovery.
- Local development receipts are from an isolated EVM, not evidence of public blockchain deployment.
- Public testnet activation is paused pending [MetaMask warning review #325105](https://github.com/MetaMask/eth-phishing-detect/issues/325105). Do not bypass the alert or approve wallet requests.
- Hosted preview quotas, per-process rate limits and file signatures reduce abuse but do not constitute a full security audit or malware scan.
- No email verification or delivery, guaranteed retention, or automatic background release delivery. Existing in-app reminders are generated on activity retrieval.
- This project is not suitable for sensitive, irreplaceable or legally significant storage.
