# Contributing to Bymax Bot VPN

Thanks for your interest in contributing. This guide helps you set up the project, follow its conventions, and submit changes smoothly.

## Prerequisites

- Python `3.10+` (matches the target runtime)
- [uv](https://docs.astral.sh/uv/) for dependency management and running tools
- Git
- (Optional, for real-server testing) a host with PiVPN/WireGuard and the required permissions

## Development Setup

```bash
git clone <repo-url>
cd BymaxBotVPN
uv sync
./scripts/setup-hooks.sh
```

Git hooks in `.githooks/`:
- **pre-commit:** `uv run ruff check --fix .`
- **pre-push:** `uv run pytest -q` and `bash -n` checks on deploy/scripts (per hook configuration)

> Do not bypass hooks (`--no-verify` is not allowed).

## Local Development

```bash
make dev-telegram       # Telegram only
make dev-soroush        # Soroush only
```

Or without `make`:

```bash
uv run python -m vpnmeter
```

For environment variables, see `deploy/env.example` and the **Configuration** section in `README.md`.

## Testing and Code Quality

Before submitting changes:

```bash
uv run ruff check .
uv run pytest -q
```

- Tests must run **offline** without network access or `sudo` (use fakes and temporary SQLite databases).
- Keep `ruff` clean. Project rules (`pyproject.toml`): `E`, `F`, `I`, `UP`, `B` are enabled; `E501` is disabled for Persian strings.
- Prefer the Python 3.10+ standard library and avoid adding new dependencies unless necessary.

## Coding and Architecture Rules

- All source code lives in the `vpnmeter/` package.
- **Never run system commands outside `vpnmeter/pivpn.py`** (the audited wrapper). Do not use `shell=True`, and keep arguments within the fixed allowlist.
- Never log or expose private keys / PreSharedKeys.
- Keep all Persian UI strings in `vpnmeter/i18n.py`.
- Use **integer toman** for all money calculations (no floats).
- Keep changes consistent with the existing structure, naming, and patterns.
- For user-facing message/caption layout: use the branded header when appropriate, separate sections with a single blank line, and keep explanatory/footer text short and only when needed (no line separators like `────`).

## Repository Structure

- `vpnmeter/` — bot source code
- `tests/` — pytest tests (offline)
- `scripts/` — install/maintenance and development helper scripts
- `deploy/` — systemd units, sudoers, and env example
- `docs/` — architecture, development, and deployment docs (`ARCHITECTURE.md`, `DEVELOPMENT.md`, `DEPLOYMENT.md`)
- `assets/` — brand assets
- `CHANGELOG.md` — changelog
- `LICENSE.md` — project license

## Submitting Changes

1. Create a new branch and keep changes focused (preferably small).
2. Run tests and lint locally and ensure they pass.
3. Write clear, concise commit messages (Conventional Commits style is preferred, e.g. `fix(...)`, `feat(...)`, `refactor(...)`, `docs(...)`).
4. Open a Pull Request / Merge Request describing the problem, solution, and how it was tested.

## Versioning and Releases

Before pushing a version tag:

- Update the version in both `pyproject.toml` (`version =`) and `vpnmeter/__init__.py` (`__version__`) so they match.
- Add a matching entry at the top of `CHANGELOG.md` — a `## [x.y.z] - YYYY-MM-DD` heading with the `## Unreleased` items moved under it.
- Do not push a version tag with a stale changelog or mismatched versions.

Release notes are extracted from `CHANGELOG.md` by `scripts/changelog_notes.sh`, which both the GitHub (`release.yml`) and GitLab (`release` job) pipelines call on a `v*` tag. Preview them locally first:

```bash
scripts/changelog_notes.sh v1.2.3      # prints the section for the tag
git tag -a v1.2.3 -m "v1.2.3" && git push origin v1.2.3
```

If the changelog has no section for the tag version yet, the script falls back to `## Unreleased` and warns on stderr; it fails only when there are no notes at all.

## Bug Reports and Feature Requests

When opening an issue, please include:

- Current behavior and expected behavior
- Steps to reproduce (if applicable)
- Relevant logs/errors (without tokens, private keys, or sensitive data)
- Version/runtime environment details (if relevant)

## Security

- Do not report security vulnerabilities publicly; use a private/secure channel to contact the maintainers.
- Never include tokens, secrets, WireGuard private keys, or sensitive user data in reports or logs.