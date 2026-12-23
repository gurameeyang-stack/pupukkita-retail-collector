# Security

## Secrets

- The ingest key (`PUPUKKITA_ADMIN_KEY`) lives only in this repo's Actions
  secrets. It is not in the code or in git history.
- The workflow passes the key only to the steps that need it, uses
  `persist-credentials: false` on checkout, and pins every action to a commit
  SHA.
- Only the `https` scheme is accepted for `PUPUKKITA_BASE`.

## Report a problem

Please use GitHub private vulnerability reporting:
Security tab -> Report a vulnerability. Do not open a public issue for a
security problem.
