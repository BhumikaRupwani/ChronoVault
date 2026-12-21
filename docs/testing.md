# Verification record

## Hosted smoke test — 21 December 2026

Tested the actual Render website deployed from commit `fa10370`, using a fictional .test account, a synthetic message, one generated 40×40 PNG and a custom 45-second countdown. No real personal files, payment, external email, or wallet transaction was used.

| Check | Result |
| --- | --- |
| Registration and hosted dashboard | Passed |
| Creation with custom 45-second release and PNG attachment | Passed |
| Open button disabled and filenames/content hidden before release | Passed |
| Release countdown reached zero, open returned synthetic message | Passed |
| Local ciphertext hash verification | Passed |
| Image preview rendered (40×40 pixels) | Passed |
| ZIP archive contained message, metadata and byte-identical PNG | Passed |
| Private category/favorite save and reload persistence | Passed |
| In-app sealed and scheduled release notifications | Passed |
| Account settings page rendered | Observed; no live password reset attempted |
| Sign-out returned to unauthenticated view | Passed |

The test left one synthetic account and capsule in the hosted demo. It was signed out. The UI smoke test does not independently prove unauthorized API access resistance, long-term retention, real email delivery or public-chain security.

## Automated checks

The latest feature commit `fa10370` passed GitHub Actions. Local verification also exercised 13 Python API tests (conditional skips differ between unanchored and chain-backed modes), the TypeScript/Vite production build, and the full browser integration against an isolated Ganache EVM.

- Contract tests: commitment registration, duplicate rejection, chain time, sender-scoped records, transaction receipt/runtime checks and simulated Sepolia chain ID.
- API tests: credential/session controls, release denial, integrity tampering, recipient authorization, attachment validation, archive content and private label isolation.
- Browser tests: registration, explicit AM/PM dates, custom duration, file upload/preview/download, categories, recovery, notifications, mobile rendering and simulated wallet rejection/recovery.
- CI also runs PostgreSQL and hosted-container smoke coverage. See [workflow file](../.github/workflows/ci.yml) and [Actions](https://github.com/BhumikaRupwani/ChronoVault/actions) for actual run status.

## Not verified

Public Sepolia, real MetaMask signing, external email delivery, production security penetration testing, guaranteed backups or long-term data availability. The [MetaMask warning review](https://github.com/MetaMask/eth-phishing-detect/issues/325105) remains pending; do not bypass it.
