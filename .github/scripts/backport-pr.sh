#!/usr/bin/env bash
set -euo pipefail

target="version-16"
repo="$GITHUB_REPOSITORY"
branch="backport/$target/pr-$PR_NUMBER"

report() {
	echo "$1"
	[[ "${DRY_RUN:-}" == 1 ]] || gh pr comment "$PR_NUMBER" -R "$repo" --body "$1"
}

existing=$(gh pr list -R "$repo" --base "$target" --head "$branch" --state all \
	--json number,state --jq '[.[] | select(.state != "CLOSED")][0].number // empty')
if [[ -n "$existing" ]]; then
	echo "::notice::#$PR_NUMBER already has backport #$existing."
	exit 0
fi

title=$(gh api "repos/$repo/pulls/$PR_NUMBER" --jq .title)
author=$(gh api "repos/$repo/pulls/$PR_NUMBER" --jq .user.login)
merge_sha=$(gh api "repos/$repo/pulls/$PR_NUMBER" --jq .merge_commit_sha)

git fetch -q origin develop "$target"
git checkout -qB "$branch" "origin/$target"
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

pick=(git cherry-pick -x)
commits=()
if git rev-parse -q --verify "$merge_sha^2" >/dev/null; then
	pick+=(-m 1)
	commits=("$merge_sha")
else
	commit="$merge_sha"
	while [[ "$(gh api "repos/$repo/commits/$commit/pulls" --jq "any(.number == $PR_NUMBER)")" == true ]]; do
		commits=("$commit" ${commits[@]+"${commits[@]}"})
		commit=$(git rev-parse "$commit^")
	done
fi
[[ ${#commits[@]} -gt 0 ]] || {
	echo "::error::Found no commits for #$PR_NUMBER on develop."
	exit 1
}

for commit in "${commits[@]}"; do
	"${pick[@]}" "$commit" && continue
	conflicts=$(git diff --name-only --diff-filter=U)
	if [[ -z "$conflicts" ]] && git rev-parse -q --verify CHERRY_PICK_HEAD >/dev/null && git diff --quiet HEAD; then
		git cherry-pick --skip
		continue
	fi
	git cherry-pick --abort || true
	report "Could not backport this to \`$target\`. These files conflict:

\`\`\`text
$conflicts
\`\`\`

To do it by hand:

\`\`\`bash
git fetch origin develop $target
git checkout -b $branch origin/$target
${pick[*]} ${commits[*]}
\`\`\`

Fix the conflicts, run \`git cherry-pick --continue\`, push the branch and open a pull request into \`$target\`."
	exit 1
done

if git diff --quiet "origin/$target" HEAD; then
	report "Nothing to backport. \`$target\` already has these changes."
	exit 0
fi

git log --oneline "origin/$target..HEAD"
if [[ "${DRY_RUN:-}" == 1 ]]; then
	echo "::notice::Dry run. Not pushing $branch."
	exit 0
fi

git push -q --force origin "HEAD:refs/heads/$branch"
url=$(gh pr create -R "$repo" --base "$target" --head "$branch" \
	--title "$title (backport #$PR_NUMBER)" --body "Backport of #$PR_NUMBER to \`$target\`.")
echo "$url"
gh api "repos/$repo/issues/${url##*/}/assignees" -f "assignees[]=$author" --silent ||
	echo "::warning::Could not assign $author."
