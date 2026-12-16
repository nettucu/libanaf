# Branches, commits and pull requests

- Branch `<type>/<short-task-name>`, type one of `feat`, `fix`, `docs`, `refactor`, `test`, `chore`.
- Conventional commit subjects (`fix(ubl): accept empty cbc:Name in PartyName`).
- Squash cosmetic or fixup commits before opening a PR.
- PR descriptions summarize the change, list the validation commands run, and link the tracking issue (`Closes #N`).
- A PR that touches `libanaf/` goes through `/code-review` against `main` before you ask for approval; fix its findings
  or list the ones you leave, with the reason, in the PR.
- The user is the sole reviewer and GitHub blocks self-approval, so their "approve and merge" is the approval:
  `gh pr merge <N> --merge --delete-branch`. The `.claude/hooks/require-green-checks.sh` hook denies the merge until
  every CI check on that PR passes.
- A libanaf change that cabinet needs is merged here first; cabinet then picks it up in its own PR.
