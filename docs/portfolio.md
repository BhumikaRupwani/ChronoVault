# Portfolio and interview notes

## Project summary

ChronoVault is a full-stack digital time capsule prototype. Users seal messages and attachments, schedule release, organize their capsules, and verify encrypted-content integrity. The design includes an optional Solidity commitment registry with local development-chain and wallet-integration tests. The hosted demonstration runs in off-chain mode on Render and Neon PostgreSQL.

## Suggested resume entry

**ChronoVault | React, TypeScript, FastAPI, PostgreSQL, Solidity, Docker**

- Developed an encrypted time-capsule prototype with scheduled release, account-private access, attachment previews, categories and secure ZIP exports.
- Integrated SHA-256 ciphertext commitments with a Solidity registry and tested wallet ownership, receipt verification and time-lock enforcement on isolated EVM networks.
- Deployed an off-chain preview on Render with Neon PostgreSQL and validated core workflows through API, contract, browser and live smoke tests.

Adapt these statements to reflect the work you can explain and your actual implementation contributions. Do not claim a public-chain deployment, independent security audit, guaranteed retention or end-to-end encryption.

## Interview topics to understand

| Question | Technical explanation |
| --- | --- |
| Why store a hash on-chain instead of files? | Commitments provide a way to compare encrypted bytes without publishing private content or paying to store large files on-chain. |
| What stops early access? | The backend checks account authorization, timestamp and ciphertext integrity before decrypting. Anchored records additionally require a matching registry record and blockchain time. |
| What is Fernet? | An authenticated symmetric encryption format; the same service-held key is needed to encrypt and decrypt. It is not a trustless time-release scheme. |
| How does sharing work? | The sealed envelope binds the recipient account identifier and release time, and both creator and recipient must pass the same access checks. |
| What happens if a wallet transaction fails? | The encrypted draft remains pending; the application verifies the eventual receipt before confirming the anchored capsule. |
| What is the biggest limitation? | The service holds the encryption key, so privileged operators could decrypt early. The hosted demo has no public blockchain anchor; it is not suitable for sensitive long-term storage. |
| How was the project tested? | Python API tests, Solidity tests on isolated EVM networks, TypeScript builds, Playwright browser tests and a live hosted off-chain smoke test with synthetic data. |

Repository: https://github.com/BhumikaRupwani/ChronoVault

Hosted preview: https://chronovault-bhumika.onrender.com
