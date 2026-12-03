# Ansible (phase 2 — not implemented)

Planned scope:

- `playbooks/observability.yml` — install Docker on the observability host and
  deploy this repository's compose stack with environment-specific values.
- `playbooks/remediation.yml` — distribute the allowlisted remediation scripts
  (`/opt/remediation/*.sh`, root-owned, `0750`) and the SSM documents that wrap them.
- Roles kept idempotent and tested with Molecule.

See [`docs/roadmap.md`](../../docs/roadmap.md).
