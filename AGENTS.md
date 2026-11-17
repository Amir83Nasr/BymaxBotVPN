# Bymax Bot VPN

Persian-language Telegram bot that manages a PiVPN/WireGuard server (brand: بایمکس | Bymax; package `vpnmeter/` kept for existing installs).

## Layout

- `vpnmeter/` — all source code (single importable package)
- `tests/` — pytest tests, safe to run offline (no network, no sudo)
- `scripts/` — deployment + maintenance helpers
- `docs/` — ARCHITECTURE.md, CHANGELOG.md
- `deploy/` — systemd unit, sudoers, env.example
- `assets/` — brand assets (icons/ SVG + images/ PNG)

## Tooling

- Package manager is `uv` — never pip/python directly (`uv sync`, `uv run pytest -q`, `uv run ruff ...`).
- Pre-commit (`ruff check --fix`) and pre-push (`pytest -q` + `bash -n` on deploy scripts) hooks in `.githooks/` must pass. Enable with `./scripts/setup-hooks.sh`. Never commit with `--no-verify`, never push with `--no-verify`.
- Keep `ruff` clean (`E`, `F`, `I`, `UP`, `B`; `E501` off for Persian strings). Prefer modern stdlib (3.10+) over new deps.
- Before pushing a version tag, bump the version in both `pyproject.toml` (`version =`) and `vpnmeter/__init__.py` (`__version__`) so they match, and add a matching entry on top of `CHANGELOG.md` — no tag push with a stale changelog or mismatched version.

## Git

- Never run `git commit`, `git push`, or `git tag` unless the user explicitly asked for it in the current session. Prepare and report the changes (files, diff summary, suggested message) and wait for approval.

## Docs

- All documentation must be written in English: `docs/`, `README.md`, `CONTRIBUTING.md`, `AGENTS.md`, and any new `.md` file. Persian belongs only in user-facing bot strings in `vpnmeter/i18n.py`.

## Conventions

- Python 3.10+ (matches head server). No runtime deps beyond `requests`.
- Never shell out without going through `vpnmeter.pivpn` (the audited wrapper).
- Never log or return private keys / PreSharedKeys to users.
- All Persian strings live in `vpnmeter/i18n.py`.
- All money math uses integer toman (no floats).
- All subprocess calls use a fixed allowlist of args (no `shell=True`).
- User-facing message/caption layout: separate sections with a single blank line (no dash/line separators like `────`). Typical structure: branded header (e.g. `🤖 بایمکس | Bymax`), a blank line, the main/content section (account, file/QR type, etc.), and—only when needed—a blank line followed by a short, concise explanation/footer. Keep footer text minimal; omit it when not needed (e.g. QR captions).
