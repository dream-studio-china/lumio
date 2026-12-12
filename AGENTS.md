# Lumio

## Language

Use English for all repository content, including documentation, code, identifiers, comments, test fixtures, examples, diagrams, configuration notes, and commit messages. Use Chinese only in conversation with the project owner. This rule applies to generated content and all contributors and agents.

## Working agreement

Read [status](docs/STATUS.md) and the [index](docs/README.md) first. Load only relevant requirements, designs, decisions, and specifications. Preserve the historical baseline in English. Current owner decisions take precedence. Flag conflicts explicitly.

- Work on documentation, research, and isolated experiments. Production implementation requires architecture and security review, necessary experiments, and owner approval.
- Keep Laravel Go Core modular and isolate media processing. Registered users can submit content. Full playback requires valid rights. Authorize before cache access. Never cache clear keys publicly or connect GPU nodes directly to the business database.
- Keep experiments in research. Record versions, reproduction steps, results, and limitations. Never commit credentials, source footage, or sensitive logs.
- Link tasks to requirements, designs, acceptance criteria, and failure cases. Record trade-offs in ADRs. Check links, consistency, and evidence before completion. Leave untested claims unverified. Do not self-approve changes.

## OpenCode collaboration

- The lead should delegate engineering work to the project subagents in `.opencode/opencode.jsonc`. Use `explore` for read-only discovery and `general` for work without a dedicated role. Pass reviewers the relevant diff and acceptance criteria.
- Work only within assigned paths. Return changed files, checks actually run, failures and unresolved questions. Do not commit, push or deploy unless the owner explicitly requests it.
