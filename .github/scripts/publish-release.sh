#!/usr/bin/env bash
set -euo pipefail

version_file="commera/__init__.py"
version=$(sed -nE 's/^__version__ = "(.*)"$/\1/p' "$version_file")
if [[ ! "$version" =~ ^16(\.(0|[1-9][0-9]*)){2}(-(beta|rc)\.(0|[1-9][0-9]*))?$ ]]; then
	echo "::error::$version is not a version-16 version."
	exit 1
fi

tag="v$version"
if gh api --silent "repos/$GITHUB_REPOSITORY/releases/tags/$tag" 2>/dev/null; then
	echo "::notice::$tag is already released."
	exit 0
fi

commit=$(git log -1 --first-parent --format=%H -- "$version_file")
previous=$(git -c versionsort.suffix=-beta -c versionsort.suffix=-rc tag --merged "$commit" \
	--list 'v16.*' --sort=-v:refname | grep -vxF "$tag" | head -n 1)

echo "Release $tag on $commit, notes since $previous."
if [[ "${DRY_RUN:-}" == 1 ]]; then
	echo "::notice::Dry run. Not publishing $tag."
	exit 0
fi

gh release create "$tag" -R "$GITHUB_REPOSITORY" --target "$commit" --title "$tag" \
	--generate-notes --notes-start-tag "$previous" --latest
