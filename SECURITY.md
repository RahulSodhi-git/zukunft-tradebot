# Security policy

## Reporting a vulnerability

Please do not publish exploitable details in a public issue. Use GitHub's private vulnerability reporting feature for this repository when available, or contact the repository owner privately through their GitHub profile.

Include the affected component, reproduction conditions, potential impact, and any suggested mitigation. Do not access data or systems that are not yours while investigating.

## Credentials

- Never commit `.env` files, private keys, tokens, passwords, or live exchange credentials.
- Treat any credential that has appeared in Git history as compromised and rotate it immediately.
- Use testnet keys for development, disable withdrawals, restrict permissions, and apply IP allowlists where supported.
- Store deployment secrets in an appropriate secrets manager.

## Supported scope

Security fixes are prioritized on `main`. Source-snapshot and purpose branches may not receive fixes independently; changes should be merged through the unified mainline.

## Trading safety

Automated trading adds operational and financial risk beyond software security. Validate order limits, failure modes, rate limits, logging, and emergency-stop behavior with simulated or testnet execution before any real-market evaluation.
