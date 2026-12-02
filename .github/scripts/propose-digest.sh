#!/usr/bin/env bash
set -euo pipefail
# Opens the Digest proposal pull request of one topic. Run by the status workflow on a
# clean checkout of main; it never runs pull request content.
# Usage: propose-digest.sh TOPIC   (env: GH_TOKEN, GH_REPO, APPROVALS, KB_LLM_*)

topic="$1"
branch="digest/${topic//\//--}"
main=$(git rev-parse HEAD)

# Only branches of this repository count; a fork's digest/<topic> must not block it.
open=$(gh pr list --head "$branch" --state open --json number,isCrossRepository \
  --jq '[.[] | select(.isCrossRepository | not)] | length')
path="digests/$topic.md"
if [ "$open" != 0 ]; then
  # An open proposal stays unless main's Digest changed after it was drafted (for example,
  # it went under review); then it is stale and a new one replaces it.
  git fetch -q origin "$branch"
  base=$(git merge-base FETCH_HEAD HEAD)
  if git diff --quiet "$base" HEAD -- "$path"; then
    echo "$topic already has an open Digest pull request."
    exit 0
  fi
  number=$(gh pr list --head "$branch" --state open --json number,isCrossRepository \
    --jq '[.[] | select(.isCrossRepository | not)][0].number')
  gh pr close "$number" --comment "Superseded: the $topic Digest changed on main after this proposal was drafted. A new proposal follows."
fi

# Draft on main without committing; an unavailable LLM or a rejected draft skips this
# topic, and the next run tries again.
if ! python -m kb digest-draft "$topic" > "$RUNNER_TEMP/draft.json"; then
  git checkout -f main && git clean -fdq digests
  exit 0
fi
cited=$(jq -r '.findings | join(", ")' "$RUNNER_TEMP/draft.json")
cp "$path" "$RUNNER_TEMP/draft.md"
git checkout -f main && git clean -fdq digests

# A contradiction puts the current Digest under review on main first, so the proposal
# branch starts from that main and does not conflict with it.
contradicts=$(jq -r '.contradicts | join(", ")' "$RUNNER_TEMP/draft.json")
note=""
if [ -n "$contradicts" ] && [ -n "$(python -m kb under-review "$topic")" ]; then
  git add digests
  git commit -m "chore: update statuses ($topic Digest under review)"
  if git push origin main; then
    main=$(git rev-parse HEAD)
    note=$'\n\n'"The current Digest is now under review: $contradicts contradict it."
  else
    git reset --hard "$main"
    note=$'\n\n'"$contradicts may contradict the current Digest; it could not be set under review (main moved)."
  fi
fi

git checkout -B "$branch" "$main"
mkdir -p "$(dirname "$path")"
cp "$RUNNER_TEMP/draft.md" "$path"
git add "$path"
git commit -m "chore: propose the $topic Digest"
# The branch belongs to the bot; a stale one from a closed pull request is replaced.
git push --force origin "$branch"
sha=$(git rev-parse HEAD)
git checkout main
gh pr create --base main --head "$branch" --label digest \
  --title "Digest: $topic" \
  --body "This pull request proposes the Digest of $topic, drafted by an LLM from the Topic's confirmed Findings ($cited), which it cites. It merges automatically once $APPROVALS maintainers approve its head commit. To change the text, open a Digest pull request with your version and close this one once yours is merged.$note"
# Events caused by the job token do not trigger the gate, so set both statuses here.
gh api "repos/$GH_REPO/statuses/$sha" -f context=kb/gate -f state=success \
  -f description="opened by the status workflow from main" > /dev/null
gh api "repos/$GH_REPO/statuses/$sha" -f context=kb/approvals -f state=pending \
  -f description="0 of $APPROVALS maintainer approvals" > /dev/null
