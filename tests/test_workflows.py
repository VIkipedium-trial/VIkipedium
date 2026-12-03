"""Static checks that keep the workflows fork-safe: privileged ones never run PR content."""
import re
import shlex
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_DIR = ROOT / ".github/workflows"
WORKFLOWS = sorted(WORKFLOW_DIR.glob("*.yml"))
PRIVILEGED = ("gate.yml", "approvals.yml")
PR_DATA = ROOT / ".github/actions/pr-data/action.yml"
DATA_PATHS = {"findings", "confirmations", "digests", "design-notes", "topics.yml", "rules.yml",
              "CONTRIBUTORS", "MAINTAINERS"}
PIP = re.compile(r"\b(?:python3?\s+-m\s+)?pip3?\s+install\b(.*)")


def load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def privileged() -> list[Path]:
    paths = [ROOT / ".github/workflows" / name for name in PRIVILEGED]
    return [p for p in paths if p.exists()]


def steps(doc: dict) -> list[dict]:
    if "runs" in doc:
        return doc["runs"]["steps"]
    return [s for job in doc["jobs"].values() for s in job.get("steps", [])]


def privileged_steps() -> list[dict]:
    return [s for p in privileged() + [PR_DATA] for s in steps(load(p))]


def test_gate_workflow_exists():
    assert ROOT / ".github/workflows/gate.yml" in privileged()


def test_every_workflow_parses():
    assert WORKFLOWS
    for path in WORKFLOWS:
        doc = load(path)
        assert True in doc and "jobs" in doc, path  # PyYAML reads the "on" key as True


def test_privileged_checkout_is_main_into_tool():
    for path in privileged():
        for step in steps(load(path)):
            if str(step.get("uses", "")).startswith("actions/checkout"):
                options = step.get("with", {})
                if options == PRIVATE_CHECKOUT:
                    continue  # the private store, read only by the gate (see below)
                assert "ref" not in options and "repository" not in options, path
                assert options["path"] == "tool", path


def test_privileged_checkout_never_persists_credentials():
    for path in privileged():
        for step in steps(load(path)):
            if str(step.get("uses", "")).startswith("actions/checkout"):
                assert step.get("with", {}).get("persist-credentials") is False, path


def test_pr_data_fetch_authenticates_inline_without_tracing():
    script = "\n".join(s.get("run", "") for s in steps(load(PR_DATA)))
    assert "set -x" not in script
    assert "fetch --no-tags" in script
    assert 'http.https://github.com/.extraheader="AUTHORIZATION: basic $auth"' in script
    assert """printf 'x-access-token:%s' "$GH_TOKEN" | base64 -w0""" in script
    assert script.index('echo "::add-mask::$auth"') < script.index("extraheader")


def test_pr_data_uses_fully_qualified_refs():
    doc = load(PR_DATA)
    script = "\n".join(s.get("run", "") for s in steps(doc))
    assert '"+pull/$PR/head:refs/kb/pr"' in script
    assert "merge-tree --write-tree refs/remotes/origin/main refs/kb/pr" in script
    assert 'base_sha=$(git rev-parse refs/remotes/origin/main)' in script
    assert "extract refs/remotes/origin/main ../base" in script
    assert 'diff --raw --no-renames refs/remotes/origin/main "$tree"' in script
    assert "base_sha" in doc["outputs"]


def test_privileged_jobs_run_only_on_open_prs_and_scope_the_token():
    for path in privileged():
        doc = load(path)
        assert "GH_TOKEN" not in doc.get("env", {}), path
        for job in doc["jobs"].values():
            assert "GH_TOKEN" not in job.get("env", {}), path
    for job in load(WORKFLOW_DIR / "gate.yml")["jobs"].values():
        assert "github.event.pull_request.state == 'open'" in job.get("if", "")


def test_approvals_stops_unless_the_pr_is_open():
    # workflow_run carries no pull request, so the job reads it and stops in a step.
    for job in load(WORKFLOW_DIR / "approvals.yml")["jobs"].values():
        ids = [s.get("id") for s in job["steps"]]
        assert "open" in ids
        guard = job["steps"][ids.index("open")]
        assert '"$(jq -r .state <<< "$pr")" != open' in guard["run"]
        assert '"$(jq -r .base.ref <<< "$pr")" != main' in guard["run"]
        assert '"$(jq -r .base.repo.full_name <<< "$pr")" != "$GH_REPO"' in guard["run"]
        assert 'echo "open=false" >> "$GITHUB_OUTPUT"' in guard["run"]
        for step in job["steps"][ids.index("open") + 1:]:
            assert "steps.open.outputs.open == 'true'" in step.get("if", ""), step.get("name")


def test_gate_merges_only_onto_the_judged_main():
    act = next(s["run"] for s in steps(load(ROOT / ".github/workflows/gate.yml"))
               if s.get("name") == "Act on the decision")
    check = act.index('gh api "repos/$GH_REPO/git/ref/heads/main" --jq .object.sha')
    assert '"$BASE_SHA"' in act[check:check + 200]
    assert check < act.index("no approval needed") < act.index("gh pr merge")
    assert "main changed while this pull request was checked" in act


def test_privileged_local_actions_come_from_tool():
    for step in privileged_steps():
        uses = str(step.get("uses", ""))
        if uses.startswith("."):
            assert uses.startswith("./tool/"), uses


def test_privileged_python_runs_in_tool():
    found = False
    for step in privileged_steps():
        if "python -m kb" in step.get("run", ""):
            found = True
            assert step.get("working-directory") == "tool", step.get("name")
    assert found


def test_privileged_pip_installs_only_tool():
    targets = [m.group(1).split() for step in privileged_steps()
               for m in PIP.finditer(step.get("run", ""))]
    assert targets
    assert all(t == ["./tool"] for t in targets), targets


def test_pip_pattern_catches_variants():
    for line in ("pip3 install x", "python -m pip install x", "python3 -m pip  install x"):
        assert PIP.search(line).group(1).split() == ["x"]


def test_privileged_run_never_interpolates_expressions():
    for step in privileged_steps():
        assert "${{" not in step.get("run", ""), step.get("name")


def test_pr_data_archives_only_data_paths():
    doc = load(PR_DATA)
    script = "\n".join(s.get("run", "") for s in steps(doc))
    declared = {s["env"]["DATA_PATHS"] for s in steps(doc) if "DATA_PATHS" in s.get("env", {})}
    assert declared and all(set(d.split()) == DATA_PATHS for d in declared)
    archive_lines = [line.strip() for line in script.splitlines() if "git archive" in line]
    assert archive_lines
    for line in archive_lines:
        args = shlex.split(line.split("|")[0])
        assert args[args.index("--") + 1:] == ["$paths"], line
    assert re.search(r'paths=\$\(git ls-tree --name-only "\$1" -- \$DATA_PATHS\)', script)


def test_pr_data_never_checks_out_the_pr():
    for step in steps(load(PR_DATA)):
        assert "checkout" not in step.get("run", "") and "uses" not in step


def test_approvals_is_privileged_and_checked():
    assert "approvals.yml" in PRIVILEGED
    assert WORKFLOW_DIR / "approvals.yml" in privileged()
    on = load(WORKFLOW_DIR / "approvals.yml")[True]
    assert on == {"workflow_run": {"workflows": ["review"], "types": ["completed"]}}


def test_review_workflow_has_no_permissions_and_no_kb():
    doc = load(WORKFLOW_DIR / "review.yml")
    assert doc[True] == {"pull_request_review": {"types": ["submitted", "dismissed"]}}
    assert doc["permissions"] == {}
    all_steps = steps(doc)
    for step in all_steps:
        run = step.get("run", "")
        assert "${{" not in run and "kb" not in run and not PIP.search(run), step.get("name")
        assert not str(step.get("uses", "")).startswith("actions/checkout")
    record = next(s for s in all_steps if "pr-number.txt" in s.get("run", ""))
    assert record["env"]["PR_NUMBER"] == "${{ github.event.pull_request.number }}"
    upload = next(s for s in all_steps if str(s.get("uses", "")).startswith("actions/upload-artifact"))
    assert upload["with"] == {"name": "pr-number", "path": "pr-number.txt"}


def test_approvals_validates_pr_number():
    all_steps = steps(load(WORKFLOW_DIR / "approvals.yml"))
    download = next(i for i, s in enumerate(all_steps)
                    if str(s.get("uses", "")).startswith("actions/download-artifact"))
    options = all_steps[download]["with"]
    assert options["name"] == "pr-number"
    assert options["run-id"] == "${{ github.event.workflow_run.id }}"
    assert options["github-token"] == "${{ github.token }}"
    check = next(i for i, s in enumerate(all_steps) if "^[0-9]+$" in s.get("run", ""))
    checkout = next(i for i, s in enumerate(all_steps)
                    if str(s.get("uses", "")).startswith("actions/checkout"))
    assert download < check < checkout


def test_approvals_merges_only_safe_kinds_onto_the_judged_main():
    act = next(s["run"] for s in steps(load(WORKFLOW_DIR / "approvals.yml"))
               if s.get("name") == "Act on the decision")
    check = act.index('gh api "repos/$GH_REPO/git/ref/heads/main" --jq .object.sha')
    assert '"$BASE_SHA"' in act[check:check + 200]
    merge = act.index('gh pr merge "$PR_NUMBER" --squash --match-head-commit "$HEAD_SHA"')
    assert act.index("governance|rule-change)") < check < merge
    assert merge < act.index("gh workflow run status.yml --ref main")


def test_status_pushes_with_deploy_key():
    for name in ("status.yml",):
        doc = load(WORKFLOW_DIR / name)
        checkouts = [s for s in steps(doc) if str(s.get("uses", "")).startswith("actions/checkout")
                     and s.get("with") != PRIVATE_CHECKOUT]
        assert checkouts, name
        for step in checkouts:
            assert step["with"]["ssh-key"] == "${{ secrets.STATUS_DEPLOY_KEY }}", name
        assert doc["permissions"]["contents"] == "read", name


def test_status_validates_and_opens_promotion_prs():
    doc = load(WORKFLOW_DIR / "status.yml")
    assert doc["permissions"] == {"contents": "read", "pull-requests": "write", "statuses": "write"}
    runs = [s.get("run", "") for s in steps(doc)]
    assert runs.index("python -m kb validate") < runs.index("python -m kb status --write --private private")
    script = "\n".join(runs)
    assert "chore: update statuses" in doc["jobs"]["status"]["if"]
    assert '--head "promotion/$id" --state open --json number,isCrossRepository' in script
    assert "--jq '[.[] | select(.isCrossRepository | not)] | length'" in script
    assert 'git push --force origin "promotion/$id"' in script
    assert '--label promotion' in script


PRIVATE_CHECKOUT = {"repository": "bgschf/VIkipedium-private", "path": "private",
                    "ssh-key": "${{ secrets.PRIVATE_STORE_KEY }}", "persist-credentials": False}
TEMPLATES = ROOT / "ops/private-store/workflows"


def test_gate_checks_out_private_store():
    for name in ("gate.yml", "approvals.yml", "status.yml"):
        doc = load(WORKFLOW_DIR / name)
        found = [s for s in steps(doc) if s.get("with", {}).get("repository") == "bgschf/VIkipedium-private"]
        assert len(found) == 1 and found[0]["with"] == PRIVATE_CHECKOUT, name
        script = "\n".join(s.get("run", "") for s in steps(doc))
        assert "private/" not in script.replace("--private private", "").replace("--private ../private", ""), name


def test_seal_key_only_in_decide_step():
    for name in ("gate.yml", "approvals.yml"):
        doc = load(WORKFLOW_DIR / name)
        holders = [s.get("name") for s in steps(doc) if "KB_SEAL_KEY" in str(s)]
        assert holders == ["Decide"], name
        decide = next(s for s in steps(doc) if s.get("name") == "Decide")
        assert decide["env"]["KB_SEAL_KEY"] == "${{ secrets.KB_SEAL_KEY }}"
        assert "--private ../private" in decide["run"]
        assert "KB_SEAL_KEY" not in str(doc.get("env", {}))


def test_status_uses_private_and_writes_counts():
    doc = load(WORKFLOW_DIR / "status.yml")
    script = "\n".join(s.get("run", "") for s in steps(doc))
    assert "python -m kb promotions --private private" in script
    assert 'python -m kb promote "$id" --private private' in script
    counts = next(s for s in steps(doc) if "python -m kb counts --write" in s.get("run", ""))
    assert counts["env"] == {"KB_SEAL_KEY": "${{ secrets.KB_SEAL_KEY }}"}
    assert "git add findings counts.yml" in script


def test_data_paths_hold_no_membership_files():
    text = PR_DATA.read_text(encoding="utf-8")
    assert "members.yml" not in text and "tracked-projects.yml" not in text


def test_members_workflow_moved_out():
    assert not (WORKFLOW_DIR / "members.yml").exists()
    doc = load(TEMPLATES / "members.yml")
    assert doc[True] == {"schedule": [{"cron": "0 6 * * 1"}], "workflow_dispatch": None}
    assert "python -m kb members --private . --write" in "\n".join(s.get("run", "") for s in steps(doc))
    doc = load(TEMPLATES / "tracked.yml")
    assert doc[True] == {"schedule": [{"cron": "0 16 * * *"}], "workflow_dispatch": None}
    script = "\n".join(s.get("run", "") for s in steps(doc))
    assert "python -m kb tracked-sync --private . --write" in script and "sync/tracked" in script


def test_private_store_templates_install_from_main():
    for path in TEMPLATES.glob("*.yml"):
        doc = load(path)
        script = "\n".join(s.get("run", "") for s in steps(doc))
        assert "pip install git+https://github.com/bgschf/VIkipedium@main" in script, path.name
        assert "secrets." not in path.read_text(encoding="utf-8"), path.name


def test_bot_workflows_never_run_on_pull_requests():
    for name in ("status.yml",):
        doc = load(WORKFLOW_DIR / name)
        on = doc[True]
        assert doc["concurrency"] == {"group": "main-writer", "cancel-in-progress": False}, name
        for job in doc["jobs"].values():
            assert "github.ref == 'refs/heads/main'" in job.get("if", ""), name
        assert not {"pull_request", "pull_request_target", "pull_request_review"} & set(on), name


def test_status_workflow_posts_both_statuses_on_promotion_prs():
    doc = load(WORKFLOW_DIR / "status.yml")
    assert doc["permissions"]["statuses"] == "write"
    step = next(s for s in steps(doc) if s.get("name") == "Open promotion pull requests")
    assert "context=kb/gate" in step["run"] and "context=kb/approvals" in step["run"]


def test_gate_triages_between_decide_and_act():
    names = [s.get("name") for s in steps(load(WORKFLOW_DIR / "gate.yml"))]
    assert names.index("Decide") < names.index("Triage") < names.index("Count approvals") < names.index("Act on the decision")


def test_only_triage_and_digest_steps_get_the_llm_key():
    allowed = {("gate.yml", "Triage"), ("status.yml", "Open Digest pull requests")}
    found = set()
    for path in WORKFLOWS:
        doc = load(path)
        assert "GEMINI_API_KEY" not in yaml.safe_dump({k: v for k, v in doc.items() if k != "jobs"})
        for job in doc["jobs"].values():
            assert "GEMINI_API_KEY" not in yaml.safe_dump({k: v for k, v in job.items() if k != "steps"})
        for step in steps(doc):
            if "GEMINI_API_KEY" in yaml.safe_dump(step):
                assert (path.name, step["name"]) in allowed
                assert "continue-on-error" not in step
                found.add((path.name, step["name"]))
    assert found == allowed


def test_approvals_count_reads_the_decision():
    step = next(s for s in steps(load(WORKFLOW_DIR / "gate.yml")) if s.get("name") == "Count approvals")
    assert "--decision ../decision.json" in step["run"]


def test_triage_step_runs_exactly_when_decide_runs_and_gates_act():
    gate_steps = {s.get("name"): s for s in steps(load(WORKFLOW_DIR / "gate.yml"))}
    assert gate_steps["Triage"]["if"] == gate_steps["Decide"]["if"]
    assert "if" not in gate_steps["Act on the decision"]


def test_gate_reruns_when_a_label_is_removed():
    doc = load(WORKFLOW_DIR / "gate.yml")
    assert "unlabeled" in doc[True]["pull_request_target"]["types"]


def test_gate_comment_built_by_kb_comment():
    gate_steps = {s.get("name"): s for s in steps(load(WORKFLOW_DIR / "gate.yml"))}
    names = list(gate_steps)
    assert names.index("Count approvals") < names.index("Write the comment") < names.index("Act on the decision")
    write = gate_steps["Write the comment"]
    assert write["if"] == gate_steps["Decide"]["if"]
    assert "python -m kb comment --decision ../decision.json --previous" in write["run"]
    assert 'select(.user.login == "github-actions[bot]" and (.body | contains("<!-- kb-gate -->")))' in write["run"]
    assert "KB_LLM_API_KEY" not in str(write.get("env"))
    act = gate_steps["Act on the decision"]["run"]
    assert "body=$(cat comment.md)" in act and 'body="$message"' not in act


def test_gate_comment_fetch_never_blocks_the_statuses():
    run = next(s for s in steps(load(WORKFLOW_DIR / "gate.yml")) if s.get("name") == "Write the comment")["run"]
    assert '|| ids=""' in run and '|| : > "$previous"' in run


def test_approvals_merges_digests_and_design_note_kinds_automatically():
    run = (WORKFLOW_DIR / "approvals.yml").read_text(encoding="utf-8")
    assert ("promotion|resolution|new-topic|digest|new-note|new-option|note-change|report-redaction)"
            " automatic=true ;;") in run



def status_step(name):
    return next(s for s in steps(load(WORKFLOW_DIR / "status.yml")) if s.get("name") == name)


PROPOSE = ROOT / ".github/scripts/propose-digest.sh"


def test_propose_script_skips_open_proposals_before_drafting():
    script = PROPOSE.read_text(encoding="utf-8")
    assert script.startswith("#!/usr/bin/env bash\nset -euo pipefail\n")
    assert script.index("gh pr list --head") < script.index("python -m kb digest-draft")
    assert "isCrossRepository" in script


def test_propose_script_sets_both_statuses_and_label():
    script = PROPOSE.read_text(encoding="utf-8")
    assert "--label digest" in script
    assert "context=kb/gate" in script and "context=kb/approvals" in script


def test_propose_script_skips_a_failed_draft():
    assert "if ! python -m kb digest-draft" in PROPOSE.read_text(encoding="utf-8")


def test_under_review_commit_message_matches_the_loop_guard():
    doc = load(WORKFLOW_DIR / "status.yml")
    assert "chore: update statuses" in doc["jobs"]["status"]["if"]
    assert 'git commit -m "chore: update statuses (' in PROPOSE.read_text(encoding="utf-8")


def test_digest_step_isolates_topics_and_refreshes_main():
    run = status_step("Open Digest pull requests")["run"]
    assert "topics=$(python -m kb digest-proposals)" in run
    assert run.index("git fetch origin main") < run.index("bash .github/scripts/propose-digest.sh")
    assert 'if ! bash .github/scripts/propose-digest.sh "$topic"' in run
    assert 'grep -qxF "$topic"' in run
    assert 'exit "$failed"' in run


def test_digest_step_model_variable():
    env = status_step("Open Digest pull requests")["env"]
    assert env["KB_LLM_API_KEY"] == "${{ secrets.GEMINI_API_KEY }}"
    assert env["KB_LLM_MODEL"] == "${{ vars.KB_LLM_MODEL || 'gemini-flash-lite-latest' }}"


def test_status_commit_adds_digests():
    run = status_step("Commit status changes")["run"]
    assert "git add findings counts.yml\n" in run and "if [ -d digests ]; then git add digests; fi" in run


def test_propose_script_closes_a_stale_open_proposal():
    script = PROPOSE.read_text(encoding="utf-8")
    assert "git merge-base" in script and 'git diff --quiet "$base" HEAD -- "$path"' in script
    assert script.index("gh pr close") < script.index("python -m kb digest-draft")


def test_propose_script_lists_cited_findings_in_the_body():
    assert "jq -r '.findings | join(\", \")'" in PROPOSE.read_text(encoding="utf-8")


def test_gate_triage_runs_in_tool():
    step = next(s for s in steps(load(WORKFLOW_DIR / "gate.yml")) if s.get("name") == "Triage")
    assert step["working-directory"] == "tool"


def test_digest_step_lists_topics_from_main():
    run = status_step("Open Digest pull requests")["run"]
    assert run.index("git checkout -f -B main origin/main") < run.index("topics=$(python -m kb digest-proposals)")


def test_status_checkout_has_full_history():
    checkout = next(s for s in steps(load(WORKFLOW_DIR / "status.yml"))
                    if s.get("uses", "").startswith("actions/checkout"))
    assert checkout["with"]["fetch-depth"] == 0


def test_private_store_templates_fail_on_pipe_errors():
    for path in TEMPLATES.glob("*.yml"):
        assert load(path).get("defaults") == {"run": {"shell": "bash"}}, path.name


def test_private_checkout_is_git_ignored():
    assert "private/" in (ROOT / ".gitignore").read_text(encoding="utf-8").split()
