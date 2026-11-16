SHELL := /bin/bash
.DEFAULT_GOAL := help

# ─── RUN ──────────────────────────────────────────────────
# Platform selection comes from the env (PLATFORM=all|telegram|soroush,
# METER_ENABLED=0|1) — see deploy/env.example. Keep the metering thread
# (METER_ENABLED) on exactly one process when splitting the platforms.

# Scratch DB shared by the split dev targets so a Telegram and a Soroush
# dev process see the same users/peers. Plain `make dev` uses a fresh one.
DEV_DIR ?= $(CURDIR)/.devdata

.PHONY: dev dev-telegram dev-soroush production production-telegram production-soroush help

dev: ## Run dev bot, both platforms (real transports, fake pivpn/scratch DB)
	uv run python scripts/dev_watch.py

dev-telegram: ## Run dev bot, Telegram only (shared .devdata DB, metering on)
	PLATFORM=telegram METER_ENABLED=1 DEV_DIR=$(DEV_DIR) \
		uv run python scripts/dev_watch.py

dev-soroush: ## Run dev bot, Soroush only (shared .devdata DB, no metering)
	PLATFORM=soroush METER_ENABLED=0 DEV_DIR=$(DEV_DIR) \
		uv run python scripts/dev_watch.py

production: ## Run production bot, both platforms (.env)
	uv run python -m vpnmeter

production-telegram: ## Run production bot, Telegram only (metering on)
	uv run python -m vpnmeter --platform telegram

production-soroush: ## Run production bot, Soroush only (metering off)
	uv run python -m vpnmeter --platform soroush --no-meter

help: ## Show this help
	@printf '\033[1;97mBymax Bot VPN\033[0m\n'
	@printf '\033[90mPersian Telegram bot for PiVPN/WireGuard\033[0m\n'
	@printf '\n'
	@printf '\033[1;32mUsage:\033[0m make <COMMAND>\n'
	@printf '\n'
	@printf '\033[1;32mCommands:\033[0m\n'
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | grep -v '^help:' | awk 'BEGIN {FS = ":.*?## "} {printf "  \033[34m%-19s\033[0m \033[97m%s\033[0m\n", $$1, $$2}'
