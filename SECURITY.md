# Security Policy

## Reporting a vulnerability

Please report security issues privately via GitHub Security Advisories
("Report a vulnerability" on the Security tab) instead of opening a public
issue. Include reproduction steps, affected version/commit and impact.

## Scope notes

- Bot tokens, GAS shared secrets and stock contents are stored encrypted
  (AES-256-GCM); never commit real secrets, tokens or customer data.
- Each shop runs its own GAS reconciler; the platform never holds shop bank
  passwords.
- Dev/test secrets must be revoked/rotated before any production launch.
