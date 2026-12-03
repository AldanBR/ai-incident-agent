# Terraform (phase 2 — skeleton)

Nothing is provisioned yet. This directory pins Terraform/provider versions and
declares the inputs so CI already runs `terraform fmt -check` and
`terraform validate`. The planned modules are listed in [`main.tf`](main.tf) and
tracked in [`docs/roadmap.md`](../../docs/roadmap.md).

```bash
terraform -chdir=infra/terraform init -backend=false
terraform -chdir=infra/terraform validate
```
