#!/usr/bin/env bash
# Print the release notes for a tag, extracted from CHANGELOG.md.
#
# Usage: scripts/changelog_notes.sh v1.2.3 > body.md
#
# Matches a `## [1.2.3] - 2026-01-01`, `## 1.2.3` or `## v1.2.3` heading and
# prints everything until the next `## ` heading. When the changelog has no
# section for that version yet (the common case: work lives under
# `## Unreleased`), it falls back to the `## Unreleased` section and warns on
# stderr, so a release job fails loudly only when there are no notes at all.
#
# Plain bash string handling on purpose: awk's `-v` drops backslashes, which
# makes `\[`-style regexes unreliable across awk implementations.
set -euo pipefail

tag="${1:-}"
if [ -z "$tag" ]; then
    echo "usage: $(basename "$0") <tag> (e.g. v1.2.3)" >&2
    exit 2
fi

root="$(cd "$(dirname "$0")/.." && pwd)"
file="$root/CHANGELOG.md"
if [ ! -f "$file" ]; then
    echo "error: $file not found" >&2
    exit 1
fi

ver="${tag#v}"

heading_version() {
    # "## [v1.2.3] - 2026-01-01" -> "1.2.3"
    local h="${1#\#\# }"
    h="${h%% -*}"
    h="${h#[}"
    h="${h%]}"
    h="${h#v}"
    printf '%s' "$h" | tr -d '[:space:]'
}

extract() {
    # $1 = version to look for (e.g. 1.2.3 or Unreleased); prints its body.
    local want="$1" found=0 line body=""
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in
            "## "*)
                [ "$found" = 1 ] && break
                if [ "$(heading_version "$line")" = "$want" ]; then
                    found=1
                fi
                ;;
            *)
                [ "$found" = 1 ] && body+="$line"$'\n'
                ;;
        esac
    done < "$file"
    printf '%s' "$body"
}

notes="$(extract "$ver")"
if [ -z "$(printf '%s' "$notes" | tr -d '[:space:]')" ]; then
    echo "warning: no '## ${ver}' section in CHANGELOG.md; using '## Unreleased'" >&2
    notes="$(extract Unreleased)"
fi
if [ -z "$(printf '%s' "$notes" | tr -d '[:space:]')" ]; then
    echo "error: no release notes for ${tag} in CHANGELOG.md" >&2
    exit 1
fi

printf '%s\n' "$notes"
