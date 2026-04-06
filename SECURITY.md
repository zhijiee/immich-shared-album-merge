# Security Policy

## Reporting

Please do not open public issues containing real Immich server URLs, API keys, user emails, or private library details.

If you find a security issue, report it privately to the maintainer through a non-public channel before disclosure.

## Operational guidance

- Treat `config.yaml` and any local `.env` files as secrets.
- Use dedicated API keys for this tool when possible.
- Start with dry runs and narrow `--album` executions before broad apply or cleanup runs.
