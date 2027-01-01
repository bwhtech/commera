#!/usr/bin/env bash
set -euo pipefail

registry="frappe/marketplace"
app="commera"
release_branch="version-16"
version="${TAG#v}"
pr_branch="publish/$app-$release_branch"
assets="$app-$COMMIT.tar.gz"

for attempt in $(seq 1 "${ASSET_ATTEMPTS:-40}"); do
	names=$(gh api "repos/$GITHUB_REPOSITORY/releases/tags/assets-$release_branch" --jq '.assets[].name' || true)
	grep -qxF "$assets" <<<"$names" && break
	if [[ "$attempt" == "${ASSET_ATTEMPTS:-40}" ]]; then
		echo "::error::$assets is not in the assets-$release_branch release. Check the Pre-build assets workflow, then run Publish release again."
		exit 1
	fi
	sleep 15
done

work=$(mktemp -d)
git clone -q "https://github.com/$registry" "$work/registry"
mkdir "$work/app"
git archive "$COMMIT" pyproject.toml "$app/__init__.py" | tar -x -C "$work/app"

env -u GH_TOKEN APP="$app" BRANCH="$release_branch" COMMIT="$COMMIT" CHANNEL=stable \
	python3 "$work/registry/tools/add_release.py" --app-dir "$work/app" --registry "$work/registry"

cd "$work/registry"
if git diff --quiet; then
	echo "::notice::$TAG is already in the marketplace."
	exit 0
fi
git diff
if [[ "${DRY_RUN:-}" == 1 ]]; then
	echo "::notice::Dry run. Not opening the marketplace pull request."
	exit 0
fi

title="feat($app): advertise $version from $release_branch"
body="Adds Commera [\`$version\`](https://github.com/$GITHUB_REPOSITORY/releases/tag/$TAG) from \`$release_branch\` at \`${COMMIT:0:8}\`, made with \`tools/add_release.py\`.

Prebuilt assets for that commit are in [\`assets-$release_branch\`](https://github.com/$GITHUB_REPOSITORY/releases/tag/assets-$release_branch)."

fork_owner=$(gh api user --jq .login)
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git checkout -qB "$pr_branch"
git commit -qam "$title"
git -c credential.helper= -c credential.helper='!gh auth git-credential' \
	push -qf "https://github.com/$fork_owner/marketplace" "HEAD:refs/heads/$pr_branch"

number=$(gh api -X GET "repos/$registry/pulls" -f state=open -f base=main -f head="$fork_owner:$pr_branch" \
	--jq '.[0].number // empty')
if [[ -n "$number" ]]; then
	gh api -X PATCH "repos/$registry/pulls/$number" -f title="$title" -f body="$body" --jq .html_url
else
	gh pr create -R "$registry" --base main --head "$fork_owner:$pr_branch" --title "$title" --body "$body"
fi
