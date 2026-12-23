#!/usr/bin/env bash
# Opens "chore: release vX" into version-16: develop merged in, then __version__ bumped.
# Env: GITHUB_REPOSITORY, GH_TOKEN, VERSION (optional), BACKPORTS_ONLY=1 to leave develop out,
# DRY_RUN=1 to stop before the push.
set -euo pipefail

release_branch="version-16"
version_file="commera/__init__.py"
changelog="CHANGELOG.md"
# Files that version-16 keeps different from develop.
owned_files=".github/workflows/assets.yml CHANGELOG.md commera/__init__.py pyproject.toml"

fail() {
	echo "::error::$1" >&2
	exit 1
}

# A dry run reports a blocked release and keeps going, so it can be tried at any time.
block() {
	[[ "${DRY_RUN:-}" == 1 ]] || fail "$1"
	echo "::warning::$1"
}

is_newer() {
	[[ "$1" != "$2" ]] && printf '%s\n%s\n' "${2/-/\~}" "${1/-/\~}" | sort -V -C
}

next_version() {
	if [[ "$1" =~ ^v(16\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*))-(beta|rc)\.(0|[1-9][0-9]*)$ ]]; then
		echo "${BASH_REMATCH[1]}-${BASH_REMATCH[4]}.$((BASH_REMATCH[5] + 1))"
	elif [[ "$1" =~ ^v(16\.(0|[1-9][0-9]*))\.(0|[1-9][0-9]*)$ ]]; then
		echo "${BASH_REMATCH[1]}.$((BASH_REMATCH[3] + 1))"
	else
		fail "Cannot pick the version after $1. Run the workflow with a version."
	fi
}

git fetch -q --tags origin develop "$release_branch"

open_pr=$(gh pr list -R "$GITHUB_REPOSITORY" --base "$release_branch" --state open \
	--json number,headRefName \
	--jq '[.[] | select(.headRefName | startswith("release/"))][0].number // empty')
[[ -z "$open_pr" ]] || block "Release pull request #$open_pr is still open. Merge or close it first."

previous=$(git -c versionsort.suffix=-beta -c versionsort.suffix=-rc tag --merged "origin/$release_branch" \
	--list 'v16.*' --sort=-v:refname | head -n 1)
[[ -n "$previous" ]] || fail "No v16.* tag on $release_branch."

source_branch="develop"
[[ "${BACKPORTS_ONLY:-}" != 1 ]] || source_branch="$release_branch"

# The website deploys from develop on its own, so website-only weeks need no release.
app_commits=$(git rev-list --count "$previous..origin/$source_branch" -- . ':(exclude)website')
if [[ "$app_commits" == 0 ]]; then
	echo "::notice::$source_branch has no app changes since $previous. No release."
	exit 0
fi

version="${VERSION:-}"
version="${version#v}"
[[ -n "$version" ]] || version=$(next_version "$previous")
[[ "$version" =~ ^16(\.(0|[1-9][0-9]*)){2}(-(beta|rc)\.(0|[1-9][0-9]*))?$ ]] || fail "$version is not a version-16 version."
is_newer "$version" "${previous#v}" || fail "$version is not newer than $previous."
! git rev-parse -q --verify "refs/tags/v$version" >/dev/null || fail "Tag v$version already exists."
current=$(git show "origin/$release_branch:$version_file" | sed -nE 's/^__version__ = "(.*)"$/\1/p')
if [[ "$current" == "$version" ]]; then
	block "$release_branch is already at $version but v$version is not released. Run the Publish release workflow first."
	exit 0
fi
[[ -z "$current" ]] || is_newer "$version" "$current" || fail "$release_branch is already at $current, ahead of $version."

branch="release/v$version"
bot_email="41898282+github-actions[bot]@users.noreply.github.com"
# The lease makes the force push fail if the branch moves after this check.
tip=$(git ls-remote --heads origin "refs/heads/$branch" | cut -f1)
if [[ -n "$tip" ]]; then
	git fetch -q origin "refs/heads/$branch"
	[[ "$(git log -1 --format='%ae %ce' "$tip")" == "$bot_email $bot_email" ]] ||
		block "$branch has commits that this workflow did not make. Delete the branch or release by hand."
fi

git config user.name "github-actions[bot]"
git config user.email "$bot_email"
git checkout -qB "$branch" "origin/$release_branch"

if [[ "$source_branch" == develop ]] && ! git merge -q --no-ff --no-edit -m "merge: develop into $release_branch" origin/develop; then
	conflicts=$(git diff --name-only --diff-filter=U | tr '\n' ' ')
	git merge --abort
	fail "develop does not merge cleanly into $release_branch ($conflicts). Merge a sync PR first, then run this again."
fi

sed -i -E "s/^__version__ = \".*\"$/__version__ = \"$version\"/" "$version_file"
grep -qx "__version__ = \"$version\"" "$version_file" || fail "Could not set the version in $version_file."

notes=$(gh api "repos/$GITHUB_REPOSITORY/releases/generate-notes" \
	-f tag_name="v$version" -f target_commitish="$(git rev-parse "origin/$source_branch")" \
	-f previous_tag_name="$previous" --jq .body | sed -E 's/^## /### /')
older=$(cat "$changelog" 2>/dev/null || true)
printf '%s\n' "## v$version" "" "$notes" ${older:+"" "$older"} >"$changelog"
git add "$version_file" "$changelog"
git commit -qm "chore: bump version to $version"

if [[ "$source_branch" == develop ]]; then
	drift=$(git diff --name-only origin/develop HEAD)
	unexpected=$(grep -vxF -f <(tr ' ' '\n' <<<"$owned_files") <<<"$drift" || true)
	[[ -z "$unexpected" ]] || echo "::warning::$release_branch also differs from develop in: ${unexpected//$'\n'/ }"
	summary="Merges \`develop\` into \`$release_branch\` and bumps \`__version__\` to \`$version\`."
	contents="After the merge, \`$release_branch\` differs from \`develop\` only in:

\`\`\`text
$drift
\`\`\`"
else
	summary="Bumps \`__version__\` to \`$version\`."
	contents="Ships only what is already on \`$release_branch\`. \`develop\` is not merged."
fi

echo "Release $version: $app_commits app commits since $previous."
git log --oneline -3
if [[ "${DRY_RUN:-}" == 1 ]]; then
	echo "::notice::Dry run. Not pushing $branch."
	exit 0
fi

git push -q --force-with-lease="refs/heads/$branch:$tip" origin "HEAD:refs/heads/$branch"

body=$(
	cat <<EOF
$summary

**Release notes:** edit the \`v$version\` section at the top of \`$changelog\` on this branch. Commit it as \`docs: update release notes\`, or the commit check fails.

$contents

**Merge with "Create a merge commit". Do not squash or rebase.** The Publish release workflow then tags the merge commit and publishes \`v$version\` with those notes.
EOF
)
gh pr create -R "$GITHUB_REPOSITORY" --base "$release_branch" --head "$branch" \
	--title "chore: release v$version" --body "$body"
