#!/usr/bin/env bash
# PreToolUse(Bash): deny `gh pr merge` unless every check on that PR passed.
# Blocks the agent before the merge call; GitHub branch protection is the server-side gate.
set -uo pipefail
cmd=$(jq -r '.tool_input.command // ""')
grep -qE '(^|[;&|(]|then|do)[[:space:]]*gh[[:space:]]+pr[[:space:]]+merge([[:space:]]|$)' <<<"$cmd" || exit 0

deny() {
  jq -n --arg r "$1" '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: $r}}'
  exit 0
}

# Each `gh pr merge` must name a literal PR number, so the hook knows which PR to check.
mapfile -t prs < <(grep -oE '(^|[;&|(]|then|do)[[:space:]]*gh[[:space:]]+pr[[:space:]]+merge[[:space:]]+[^;&|]*' <<<"$cmd" | grep -oE '(^|[[:space:]])#?[0-9]+([[:space:]]|$)' | tr -dc '0-9\n' | sed '/^$/d')
calls=$(grep -oE '(^|[;&|(]|then|do)[[:space:]]*gh[[:space:]]+pr[[:space:]]+merge([[:space:]]|$)' <<<"$cmd" | wc -l)
[ "${#prs[@]}" -eq "$calls" ] || deny "gh pr merge needs a literal PR number per call (no variables or loops), so the CI gate can check it."

for pr in "${prs[@]}"; do
  checks=$(gh pr checks "$pr" --json name,bucket 2>&1) || [ -n "$checks" ] || deny "Could not read checks for PR #$pr."
  jq -e 'type == "array"' >/dev/null 2>&1 <<<"$checks" || deny "Could not read checks for PR #$pr: $checks"
  [ "$(jq length <<<"$checks")" -gt 0 ] || deny "PR #$pr has no checks yet; wait for CI."
  bad=$(jq -r '[.[] | select(.bucket != "pass" and .bucket != "skipping") | "\(.name)=\(.bucket)"] | join(", ")' <<<"$checks")
  [ -z "$bad" ] || deny "PR #$pr is not green: $bad. Fix CI (or wait for pending checks) before merging."
done
exit 0
