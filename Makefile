SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help
COMPOSE := docker compose
PYTHON ?= python3
SCENARIO ?= nginx
EVAL_MIN_PASS_RATE ?= 1.0
# The scripted baseline fails the case that needs reasoning on purpose (see evals/README.md).
# For a real model, run with EVAL_ALLOW_FAIL= so every case counts.
EVAL_ALLOW_FAIL ?= 5xx-after-bad-app-deploy
EVAL_REPEAT ?= 1

.PHONY: help
help: ## Show this help
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

.env:
	cp .env.example .env

.PHONY: up
up: .env ## Build and start the whole stack
	$(COMPOSE) up -d --build
	@echo "Grafana http://127.0.0.1:3000 | Prometheus http://127.0.0.1:9090 | Alertmanager http://127.0.0.1:9093 | App http://127.0.0.1:8080"

.PHONY: demo
demo: .env ## Start the stack, inject a failure (SCENARIO=nginx|phpfpm|disk) and wait for the diagnosis
	SCENARIO=$(SCENARIO) ./scripts/demo.sh

.PHONY: down
down: ## Stop the stack (keeps volumes)
	$(COMPOSE) down

.PHONY: clean
clean: ## Stop the stack and delete its volumes
	$(COMPOSE) down -v

.PHONY: logs
logs: ## Follow the agent and MCP server logs
	$(COMPOSE) logs -f agent mcp-server

.PHONY: chaos-nginx chaos-phpfpm chaos-disk restore
chaos-nginx: ## Break the Nginx upstream (-> High5xxRate)
	./chaos/break_nginx.sh
chaos-phpfpm: ## Saturate the PHP-FPM pool (-> PhpFpmSaturated)
	./chaos/saturate_phpfpm.sh
chaos-disk: ## Fill the demo data volume (-> DiskAlmostFull)
	./chaos/fill_disk.sh
restore: ## Undo every chaos scenario
	./chaos/break_nginx.sh --restore
	./chaos/fill_disk.sh --clean

.PHONY: dev
dev: ## Create .venv with both Python packages and dev tools
	$(PYTHON) -m venv .venv
	./.venv/bin/pip install -e "./agent[dev]" -e "./mcp-server[dev]"

.PHONY: test
test: ## Run unit tests (LLM and MCP mocked)
	cd agent && pytest --cov
	cd mcp-server && pytest

.PHONY: eval
eval: ## Score the agent on recorded incidents (LLM_PROVIDER=anthropic|bedrock|ollama for a real model)
	incident-agent-eval --dir evals --repeat $(EVAL_REPEAT) --min-pass-rate $(EVAL_MIN_PASS_RATE) $(addprefix --allow-fail ,$(EVAL_ALLOW_FAIL)) --report evals/last-report.md

.PHONY: eval-snapshot
eval-snapshot: ## Refresh evals/tool_specs.json after changing an MCP tool
	$(PYTHON) scripts/snapshot_tool_specs.py

.PHONY: lint
lint: ## ruff, shellcheck, terraform fmt/validate, compose config
	ruff check .
	ruff format --check .
	shellcheck chaos/*.sh scripts/*.sh demo-app/loadgen.sh
	terraform -chdir=infra/terraform fmt -check -recursive
	$(COMPOSE) config --quiet

.PHONY: fmt
fmt: ## Auto-format Python and Terraform
	ruff check --fix .
	ruff format .
	terraform -chdir=infra/terraform fmt -recursive
