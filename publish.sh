#!/usr/bin/env bash
# publish.sh check    stop unless this checkout is the newest commit of the log's default branch and fixlog.json is committed
# publish.sh commit   the same check, then commit and push the README, the records and the charts
set -euo pipefail

stop() { printf '%s\n' "$*" >&2; exit 1; }
lookup_failed() {
  stop "Could not verify origin's default head. No refresh was published; check origin and start a fresh run."
}

git rev-parse --git-dir >/dev/null ||
  stop "There is no checkout to publish from. Add actions/checkout before Fixlog in the workflow."
default_branch=${FIXLOG_DEFAULT_BRANCH:-}
default_branch_ref="refs/heads/$default_branch"
[[ -n "$default_branch" && "$GITHUB_REF" == "$default_branch_ref" ]] ||
  stop "Refusing refresh: $GITHUB_REF is not the exact default branch $default_branch_ref."

checkout_sha=$(git rev-parse --verify HEAD 2>/dev/null) || lookup_failed
remote_head=$(git ls-remote --symref --exit-code origin HEAD 2>/dev/null) || lookup_failed
remote_ref=$(awk -F'\t' '$2 == "HEAD" && sub(/^ref: /, "", $1) {print $1}' <<< "$remote_head")
remote_sha=$(awk -F'\t' '$2 == "HEAD" && $1 !~ /^ref: / {print $1}' <<< "$remote_head")
[[ "$remote_ref" == refs/heads/* && "$remote_sha" =~ ^[0-9a-f]{40}$ ]] || lookup_failed
if [[ "$remote_ref" != "$default_branch_ref" || "$remote_sha" != "$checkout_sha" ]]; then
  printf 'Stale refresh: checkout %s (%s); origin default head %s (%s).\n' \
    "$checkout_sha" "$default_branch_ref" "$remote_sha" "$remote_ref" >&2
  stop "Use Actions > $GITHUB_WORKFLOW > Run workflow on the current default branch. Do not rerun the old event."
fi
uncommitted_settings=$(git status --porcelain --ignored -- fixlog.json)
[[ -z "$uncommitted_settings" ]] ||
  stop "fixlog.json has changes that aren't committed, so the published README wouldn't match it. Commit and push fixlog.json first."
[[ "${1:-}" == commit ]] || exit 0

generated_files=(README.md data/records.json)
for chart in data/fixes-{over-time,by-project}-{light,dark}.svg; do
  # A chart is new, changed or deleted, or the log has none. Git refuses a path that it doesn't know.
  if [[ -e "$chart" ]] || git ls-files --error-unmatch -- "$chart" >/dev/null 2>&1; then
    generated_files+=("$chart")
  fi
done
git add -- "${generated_files[@]}"
if git diff --cached --quiet -- "${generated_files[@]}"; then
  echo "No generated changes to publish."
  exit 0
fi
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Refresh public fix history" -m "${FIXLOG_SUMMARY:-}" -- "${generated_files[@]}"
if ! push_output=$(git push origin "HEAD:$default_branch_ref" 2>&1); then
  printf '%s\n' "$push_output" >&2
  case "$push_output" in
    *"error: 403"* | *"could not read Username"*)
      stop "This workflow may not write to the repository. Give it 'permissions: contents: write', and let actions/checkout keep its credentials." ;;
  esac
  stop "Publication was not confirmed; the answer above says why. If the branch advanced, use Run workflow on the current default branch."
fi
printf '%s\n' "$push_output"
