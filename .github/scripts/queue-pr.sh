#!/usr/bin/env bash
set -euo pipefail

REPO="bwhtech/commera"
AUTHOR="Rl0007"
HEAD_REPOS='["Rl0007/ls_shop", "bwhtech/commera"]'
NEEDS_A_PERSON='^(\.github|scripts)/|^\.pre-commit-config\.yaml$|(^|/)(package\.json|package-lock\.json|yarn\.lock|pyproject\.toml|\.npmrc|\.yarnrc[^/]*)$|payment|gateway|refund|^commera/(webhooks|shopper_auth|roles|storefront_access|order_access|guest)\.py$'

pull=$(gh api "repos/$REPO/pulls/$PR_NUMBER")
field() { jq -r "$1" <<< "$pull"; }

hold() {
	echo "::error::Not queued: $1"
	[[ -n "${DRY_RUN:-}" ]] && exit 1
	gh pr merge "$PR_NUMBER" --repo "$REPO" --disable-auto || true
	gh api graphql -f id="$(field .node_id)" \
		-f query='mutation($id: ID!) { dequeuePullRequest(input: {id: $id}) { clientMutationId } }' || true
	exit 1
}

[[ "$(field '[.labels[].name] | index("queue") != null')" == true ]] || hold "the queue label was removed."
[[ "$(field '[.labels[].name] | index("do not merge") == null')" == true ]] || hold "it is labelled do not merge."
[[ "$(field .draft)" == false ]] || hold "it is a draft."
[[ "$(field .base.ref)" == develop ]] || hold "it does not target develop."
[[ "$(field .user.login)" == "$AUTHOR" ]] || hold "only pull requests by $AUTHOR are queued automatically."
[[ "$(jq --argjson repos "$HEAD_REPOS" '.head.repo.full_name as $head | $repos | index($head) != null' <<< "$pull")" == true ]] ||
	hold "its branch is in an unexpected repository."

files=$(gh api --paginate "repos/$REPO/pulls/$PR_NUMBER/files?per_page=100" | jq -s 'add')
[[ "$(jq length <<< "$files")" == "$(field .changed_files)" ]] || hold "GitHub did not list every changed file."

sensitive=$(jq -r --arg pattern "$NEEDS_A_PERSON" \
	'[.[] | .filename, (.previous_filename // empty) | select(test($pattern; "i"))] | unique | join(", ")' <<< "$files")
[[ -z "$sensitive" ]] || hold "a person must merge changes to $sensitive"

[[ -n "${DRY_RUN:-}" ]] && echo "Would queue #$PR_NUMBER" && exit 0
gh pr merge "$PR_NUMBER" --repo "$REPO" --auto --match-head-commit "$(field .head.sha)"
