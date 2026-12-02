# Security Policy

## Supported versions

This project targets self-hosted deployments. Please use the latest `main` commit when reporting issues.

## Reporting a vulnerability

Please **do not** open a public GitHub issue for security problems that could expose diary content or credentials.

Prefer a private channel to the maintainer (email / direct message). Include:

- affected version / commit
- reproduction steps
- impact assessment

## Operational guidance

- Keep `.env`, `.secret`, `.dbpass`, and `data/` **out of git**
- Use a long random `SECRET_KEY`
- After creating the first admin account, keep `ALLOW_REGISTER=false` unless you intentionally want open signup
- Prefer reverse proxy + HTTPS if exposed beyond a trusted LAN
- Treat `?access_token=` attachment URLs as sensitive (they may appear in logs / Referer)
- Never paste real diary content into public issues or pull requests
