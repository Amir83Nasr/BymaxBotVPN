SHELL := /bin/bash
.DEFAULT_GOAL := help

# ─── RUN ──────────────────────────────────────────────────

.PHONY: dev production help

dev: ## Run dev bot with hot reload (real Telegram, fake pivpn/scratch DB)
	uv run python scripts/dev_watch.py

production: ## Run production bot (real pivpn/wg, .env)
	uv run python -m vpnmeter

help: ## Show this help
	@printf '\033[1;97mBymax Bot VPN\033[0m\n'
	@printf '\033[90mPersian Telegram bot for PiVPN/WireGuard\033[0m\n'
	@printf '\n'
	@printf '\033[1;32mUsage:\033[0m make <COMMAND>\n'
	@printf '\n'
	@printf '\033[1;32mCommands:\033[0m\n'
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | grep -v '^help:' | awk 'BEGIN {FS = ":.*?## "} {printf "  \033[34m%-10s\033[0m \033[97m%s\033[0m\n", $$1, $$2}'
