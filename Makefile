SHELL := /bin/bash
.DEFAULT_GOAL := help

# ─── RUN ──────────────────────────────────────────────────
# Platform selection comes from the env (PLATFORM=all|telegram|soroush,
# METER_ENABLED=0|1) — see deploy/env.example. Keep the metering thread
# (METER_ENABLED) on exactly one process when splitting the platforms.
# Only the per-platform targets are exposed here: run one Telegram process
# and one Soroush process side by side instead of a combined `all` process.
#
# All runtime state lives under one `data/` root (git-ignored), split by role:
#   data/dev/   throwaway dev DB + offsets (fake pivpn, seeded demo users)
#   data/prod/  production-like DB + offsets (real pivpn/wg, reads .env)
# DATA_DIR is overridable from the shell/env for a server-side run.
DATA_ROOT ?= $(CURDIR)/data
DEV_DIR ?= $(DATA_ROOT)/dev
DATA_DIR ?= $(DATA_ROOT)/prod

.PHONY: dev-telegram dev-soroush production-telegram production-soroush clean help

dev-telegram: ## Run dev bot, Telegram only (data/dev, shared DB, metering on)
	PLATFORM=telegram METER_ENABLED=1 DEV_DIR=$(DEV_DIR) \
		uv run python scripts/dev_watch.py

dev-soroush: ## Run dev bot, Soroush only (data/dev, shared DB, no metering)
	PLATFORM=soroush METER_ENABLED=0 DEV_DIR=$(DEV_DIR) \
		uv run python scripts/dev_watch.py

production-telegram: ## Run production bot, Telegram only (data/prod, metering on)
	DATA_DIR=$(DATA_DIR) uv run python -m vpnmeter --platform telegram

production-soroush: ## Run production bot, Soroush only (data/prod, metering off)
	DATA_DIR=$(DATA_DIR) uv run python -m vpnmeter --platform soroush --no-meter

# ─── MAINTENANCE ──────────────────────────────────────────
clean: ## Remove caches and build artifacts (keeps data/)
	rm -rf .pytest_cache .ruff_cache .mypy_cache build dist
	find . -path ./.venv -prune -o -type d -name __pycache__ -print0 | xargs -0 rm -rf
	find . -path ./.venv -prune -o \( -name '*.py[co]' -o -name '*.egg-info' \) -print0 | xargs -0 rm -rf

# ─── HELP ─────────────────────────────────────────────────
# Targets are grouped by the category passed to help_group, not by their
# position in this file, so new targets only need a plain `## description`.

# $1 = category heading, $2 = target name prefix
define help_group
	@printf '\n  \033[1;36m$1\033[0m\n'
	@grep -E '^$2[a-zA-Z0-9_-]*:.*## ' $(MAKEFILE_LIST) | \
		sed -E 's/^([a-zA-Z0-9_-]+):.*## /\1|/' | \
		while IFS='|' read -r name desc; do \
			printf '    \033[34m%-20s\033[0m \033[97m%s\033[0m\n' "$$name" "$$desc"; \
		done
endef

help: ## Show this help
	@printf '\033[1;97mBymax Bot VPN\033[0m\n'
	@printf '\033[90mPersian Telegram bot for PiVPN/WireGuard\033[0m\n'
	@printf '\n'
	@printf '\033[1;32mUsage:\033[0m make <COMMAND>\n'
	@$(call help_group,Development,dev)
	@$(call help_group,Production,production)
	@$(call help_group,Maintenance,clean)
	@printf '\n'
