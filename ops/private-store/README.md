# Private store templates

Files for the private repository `bgschf/VIkipedium-private`, which holds the tracked list
(`tracked.yml`) and the membership snapshot (`members.yml`). Copy `workflows/*.yml` into its
`.github/workflows/` at setup (see LAUNCH.md). Nothing in the private repository is ever copied
back here.

- `workflows/members.yml`: weekly, refreshes `members.yml`; only adds logins.
- `workflows/tracked.yml`: daily, syncs `tracked.yml` with VIgil's lists and opens a pull request
  on `sync/tracked`.

Both install the `kb` tool from `bgschf/VIkipedium@main` and use only the job token.
