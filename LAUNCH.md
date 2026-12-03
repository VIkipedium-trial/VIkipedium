# Launch checklist

This repository holds **sample data** until launch. Every sample Finding and
confirmation has `sample: true` in its frontmatter, and every sample account
is named `sample-*`.

Before the repository becomes the official, public version:

1. Run `python -m kb launch-check` and delete everything it lists:
   sample Findings, their confirmation folders, and `sample-*` logins in
   `CONTRIBUTORS`. Remove `sample-*` logins from the private store's
   `members.yml` too.
2. Run `python -m kb launch-check` again. It must print `OK`.
3. Run `python -m kb validate`. It must print `OK`.
4. Fill `MAINTAINERS` with the first maintainers.

## The private store and the sealing key

The tracked list and the membership snapshot live in a private repository,
`bgschf/VIkipedium-private`; hidden projects are sealed with a key pair.

1. Create the private repository. Add `tracked.yml` (`repos: []`) and
   `members.yml` (`{}`), and copy `ops/private-store/workflows/*.yml` into its
   `.github/workflows/`.
2. In the private repository: Settings, Actions, General, enable **Allow GitHub
   Actions to create and approve pull requests** (the tracked-list sync opens
   one). Run its `tracked` workflow, merge the pull request, then run `members`.
3. Read-only deploy key: `ssh-keygen -t ed25519 -f store-key -N ""`. Add
   `store-key.pub` to the private repository as a deploy key **without** write
   access, and the private key to this repository as the Actions secret
   `PRIVATE_STORE_KEY`. Delete the local key files.
4. Sealing key: `python -m kb keygen | gh secret set KB_SEAL_KEY`. It writes
   `seal-key.pub` (commit it) and sends the private key straight to the
   secret; it never touches the disk. Run it once: a new key makes every
   sealed value unreadable.

## GitHub settings

Do these once, before or at launch. The workflows need them; the ruleset
needs the repository to be public (the Free plan has no rulesets on private
repositories).

1. Settings, Actions, General: enable **Allow GitHub Actions to create and
   approve pull requests** (promotion pull requests need it).
2. Create the labels `promotion`, `disputed`, `new-topic`, `digest`, `governance`,
   `rule-change` and `needs-maintainer`.
3. Create the deploy key: `ssh-keygen -t ed25519 -f status-key -N ""`. Add
   `status-key.pub` as a deploy key **with write access** (Settings, Deploy
   keys), and the private key as the Actions secret `STATUS_DEPLOY_KEY`.
   Delete the local key files.
4. Remove the trial `# sample` logins from `CONTRIBUTORS` and `MAINTAINERS`.
   In the private store, remove the `sample-*` logins from `members.yml`, then
   run its `members` workflow once so it holds real memberships.
5. Create the ruleset for `main`:
   - require a pull request, with **0 required reviews** (approvals are
     enforced by the `kb/approvals` check, not by GitHub's reviewer rules);
   - require the status checks `kb/gate` and `kb/approvals`, with the
     expected source **GitHub Actions** for both;
   - leave **Require branches to be up to date before merging** off. The gate
     re-checks `main` right before merging, and the `status` workflow's
     `kb validate` catches the remaining seconds-long race (for example a
     duplicate id), which the owner fixes by hand;
   - bypass list: deploy keys only. The owner merges through pull requests
     like everyone else.
6. Give the maintainers the **Triage** role, not Write, so only the owner
   (admin) has Write. Their reviews still count, and Triage lets them label
   `needs-maintainer`. Residual risk: anyone with Write could post `kb/gate` and
   `kb/approvals` statuses from a workflow on a branch they push, so Write
   stays with the owner.
