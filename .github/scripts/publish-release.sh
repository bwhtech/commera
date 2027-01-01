#!/usr/bin/env bash
set -euo pipefail

version_file="commera/__init__.py"
changelog="CHANGELOG.md"

fail() {
	echo "::error::$1" >&2
	exit 1
}

[[ -f "$changelog" ]] || fail "$changelog is missing."
tag=$(sed -nE 's/^## (v[^[:space:]]+).*$/\1/p' "$changelog" | sed -n 1p)
[[ "$tag" =~ ^v16(\.(0|[1-9][0-9]*)){2}(-(beta|rc)\.(0|[1-9][0-9]*))?$ ]] ||
	fail "The top heading in $changelog is not a version-16 tag: '$tag'."

version=$(sed -nE 's/^__version__ = "(.*)"$/\1/p' "$version_file")
[[ "$tag" == "v$version" ]] || fail "$changelog says $tag but $version_file says $version."

commit=$(git log -1 --first-parent --format=%H -- "$version_file")
if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
	printf '%s\n' "tag=$tag" "commit=$commit" >>"$GITHUB_OUTPUT"
fi

if gh api --silent "repos/$GITHUB_REPOSITORY/releases/tags/$tag" 2>/dev/null; then
	echo "::notice::$tag is already released."
	exit 0
fi

notes=$(awk '/^## v/ { if (found++) exit; next } found' "$changelog")
[[ "$notes" =~ [^[:space:]] ]] || fail "$changelog has no notes for $tag."

echo "Release $tag on $commit with these notes:"
echo "$notes"
if [[ "${DRY_RUN:-}" == 1 ]]; then
	echo "::notice::Dry run. Not publishing $tag."
	exit 0
fi

# A beta or rc tag is a pre-release, so it never takes the Latest badge from a stable release.
channel=(--latest)
[[ "$tag" == *-* ]] && channel=(--prerelease --latest=false)

gh release create "$tag" -R "$GITHUB_REPOSITORY" --target "$commit" --title "$tag" \
	--notes "$notes" "${channel[@]}"
