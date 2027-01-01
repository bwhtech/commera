#!/usr/bin/env bash
set -uo pipefail

# Run E2E specs across 4 isolated sites and ports in parallel, then merge reports.
rm -rf blob-report blob-report-shards test-results playwright-report results.json .auth
mkdir -p blob-report blob-report-shards test-results

declare -a bucket1=()
declare -a bucket2=()
declare -a bucket3=()
declare -a bucket4=()

# Pin specs with site-specific needs or known heavy durations; round-robin any new specs.
rr=0
while IFS= read -r spec; do
	case "$spec" in
		journeys/onboarding-import.spec.ts|screens/lists.spec.ts)
			bucket1+=("$spec")
			;;
		screens/theme-editor.spec.ts)
			bucket2+=("$spec")
			;;
		# Coupled with e2e.yml: Stripe CLI forwards webhooks to test_site_3:8012 (bucket 3).
		journeys/shopper-buys.spec.ts|journeys/stripe-payment.spec.ts)
			bucket3+=("$spec")
			;;
		# Must not run before stripe-payment on one server: it leaves "no gateways" in that process's cache.
		journeys/shopper-orders.spec.ts|smoke/routes.spec.ts|screens/state-flows.spec.ts|screens/navigation-footer.spec.ts)
			bucket4+=("$spec")
			;;
		*)
			case $((rr % 4)) in
				0) bucket1+=("$spec") ;;
				1) bucket2+=("$spec") ;;
				2) bucket3+=("$spec") ;;
				3) bucket4+=("$spec") ;;
			esac
			rr=$((rr + 1))
			;;
	esac
done < <(find smoke journeys screens -maxdepth 2 -name '*.spec.ts' | sort)

if [[ -f journeys/stripe-payment.spec.ts ]] && [[ " ${bucket3[*]} " != *" journeys/stripe-payment.spec.ts "* ]]; then
	echo "journeys/stripe-payment.spec.ts must stay in bucket3 (Stripe webhooks forward to test_site_3:8012)" >&2
	exit 1
fi

run_bucket() {
	local id="$1" base="$2" fresh="$3"
	shift 3
	if [[ "$#" -eq 0 ]]; then
		return 0
	fi
	echo "[e2e-shard-${id}] Running on ${base}: $*"
	COMMERA_BASE="$base" \
	COMMERA_FRESH_BASE="$fresh" \
	COMMERA_AUTH_DIR=".auth/shard-${id}" \
	PLAYWRIGHT_BLOB_DIR="blob-report-shards/shard-${id}" \
	PLAYWRIGHT_OUTPUT_DIR="test-results/shard-${id}" \
	npx playwright test "$@"
}

pids=()
run_bucket 1 "http://test_site:8010" "http://fresh_site:8010" "${bucket1[@]}" > "$RUNNER_TEMP/e2e-shard-1.log" 2>&1 &
pids+=("$!")
run_bucket 2 "http://test_site_2:8011" "" "${bucket2[@]}" > "$RUNNER_TEMP/e2e-shard-2.log" 2>&1 &
pids+=("$!")
run_bucket 3 "http://test_site_3:8012" "" "${bucket3[@]}" > "$RUNNER_TEMP/e2e-shard-3.log" 2>&1 &
pids+=("$!")
run_bucket 4 "http://test_site_4:8013" "" "${bucket4[@]}" > "$RUNNER_TEMP/e2e-shard-4.log" 2>&1 &
pids+=("$!")

status=0
for pid in "${pids[@]}"; do
	wait "$pid" || status=1
done

for id in 1 2 3 4; do
	if [[ -f "$RUNNER_TEMP/e2e-shard-${id}.log" ]]; then
		echo "::group::E2E shard ${id} output"
		cat "$RUNNER_TEMP/e2e-shard-${id}.log"
		echo "::endgroup::"
	fi
done

for id in 1 2 3 4; do
	for z in blob-report-shards/shard-"${id}"/*.zip; do
		if [[ -f "$z" ]]; then
			cp "$z" "blob-report/report-shard-${id}.zip"
			break
		fi
	done
done

if ls blob-report/*.zip >/dev/null 2>&1; then
	npx playwright merge-reports --config playwright.merge.config.ts blob-report || true
fi

exit "$status"
