# Engineering guide

Proposed · 2026-12-12 · DES-27. Apply after the [implementation decision](../specifications/ARCHITECTURE_REVIEW.md#implementation-decision) for the affected scope. This guide creates no application, migration, release commitment or accepted ADR. The [delivery plan](../specifications/IMPLEMENTATION.md) assigns work. The [test strategy](../09-testing/STRATEGY.md) defines evidence.

## Where code belongs

Keep a single repository and a modular Laravel Go Core. Introduce a directory with its first working change. Confirm paths against the pinned starter before creating files. Preserve its conventions for bootstrap, routing, migrations, resources and tests.

| Proposed location | Responsibility | Boundary |
|---|---|---|
| apps/core | Laravel Go entry points, business commands, persistence, policies, publisher and durable job coordination | Sole business database owner. Never proxy media or return clear keys from Core. |
| apps/core/internal | Business packages named for their [domain owners](../03-domain/DOMAIN_MODEL.md#des-16-module-ownership), plus focused cross-module use cases | Keep one Go module initially. A domain package owns its writes and public operations. |
| apps/web | React and TypeScript viewer and creator application | Independent HTML entry and build. No staff code or Core templates. |
| apps/admin | React and TypeScript staff application | Separate bundle and future staff ingress. UI visibility conveys no permission; Core must check every staff action. |
| apps/worker | Go media executor, FFprobe and FFmpeg | Receives job-scoped capabilities. No Core database, general queue credentials or release writes. |
| apps/edge | TypeScript delivery authorization, encrypted object cache and origin resolution | Authorize each request before lookup. Only encrypted immutable assets can be shared. |
| apps/keyserver | Key Service and protected key responses | Recheck current Core approval. Separate job and playback credentials. Never share a clear-key cache. |
| tests | Cross-process contracts, browser journeys, recovery, security and performance | Package tests live beside code. Use disposable state and synthetic identities. |
| infrastructure | Local profiles, environment manifests, deployment and monitoring | Separate runtime identities. No committed secrets or live resources in local defaults. |
| research | Independent experiments and visual references | No application imports. Translate validated behavior into tests before replacing a fixture. |

Defer a root Go workspace and shared packages until a second module demonstrates a concrete need. Keep API schemas under [contracts](../04-design/API_DESIGN.md). Generate transport types only after the relevant operations are reviewed. Never share ORM entities between processes.

## Frontend builds

Run from the repository root with Node 22.23.1 and npm 10.9.8. Install once, then build either workspace or both. Keep the research prototype outside the workspace.

```sh
npm ci --include=dev --ignore-scripts --no-audit --no-fund
npm test
npm run build --workspace apps/web
npm run build --workspace apps/admin
```

`npm run build` checks both applications. Each owns its `dist/` tree. Neither build starts a server or places assets in Core. Build evidence does not establish browser compatibility or staff access control. See [ADR-011](../adr/011-frontend-boundaries.md).

## Dependencies and ownership

1. HTTP and queue adapters parse bounded inputs, recover the server-side principal, select the declared action and call a use case. They map errors and projections to the public contract. Never bind an entire request into a persistence record.
2. Use cases coordinate owner operations. For a single module keep the handler there. For cross-module work, use a coordinator that calls the owners. Owners never import the coordinator. Keep policy functions deterministic by passing explicit time and verified facts.
3. Define small interfaces at the consuming boundary when a real external dependency or test seam exists. Infrastructure implements them. Keep framework bootstrap and provider registration at the composition root. Avoid generic repository layers and packages named common or utils.
4. Follow [DES-19](../04-design/DATABASE_DESIGN.md#des-19-transactions-and-concurrency) lock order and [DES-26](../04-design/PHYSICAL_HANDOFFS.md) replay rules. The coordinator owns the outer transaction. Pass its context to every participating owner. Never silently reacquire a pool connection inside the transaction.
5. Persist business effects, command results and pending events together. Consumers commit inbox identity with the local effect. Never hold row locks during an external call. Reconcile unknown outcomes before retrying. Reject stale generations.

For example, a points purchase asks Commerce to validate the quote, Points to allocate lots and post the debit, and Entitlement to issue the right. A grant failure rolls back all writes. Playback can query coverage and bind an eligible pass. It cannot call a debit command during autoplay, preload, renewal or layout changes.

For review, inspect imports with Go package tooling and inspect SQL writes against the owner matrix. Reject cycles, cross-owner table mutations, worker imports of Core persistence and browser imports of staff-only clients. A passing build alone cannot establish these boundaries.

## Coding and review conventions

- Write identifiers, documentation, comments, fixtures and commit messages in English. Keep localized UI strings in translation resources. Preserve stable identifiers across navigation and locale changes.
- Format Go with gofmt. Pass context explicitly, bound retries and concurrency, honor cancellation and close resources. Wrap errors with safe context. Map expected failures to stable domain errors. Keep credentials and private object URLs out of errors, telemetry and test reports.
- Enable TypeScript strict checking. Validate untrusted input at runtime. Use tagged states for loading, denial, retry, preview and access. Keep currency amounts and points as decimal strings on the wire. Use checked integer operations on the server. Represent deadlines as UTC instants with exclusive ends.
- Use parameterized SQL, explicit projections and deterministic ordering. Apply scope before counts and pagination. Match composite foreign keys and optimistic versions to the canonical parent. Keep migration and backfill reviews together. Document compatibility with the previous application release and recovery from an interrupted migration.
- Start from the [action matrix](../06-security/ACTIONS.csv). Unknown policy state never grants access or suggests another charge. Record a correlation ID and a safe decision reason. Never expose a private resource through a different denial shape.
- For parallel work, assign one writer per migration sequence, generated output, lockfile and contract change. Publish the proposed contract and examples before dependent integration. Keep the viewer prototype isolated. Review diffs by path and preserve unrelated changes.

## Handoff for a change

Record the task, requirement, design and test IDs, affected actors and data, failure and rollback behavior, commands run, environment, outcomes and outstanding evidence. Update the matching design and review records when behavior changes. Obtain independent code and security review before acceptance, except for the [TASK-28 owner acceptance procedure](../specifications/ARCHITECTURE_REVIEW.md#task-28-first-change-review). Keep draft decisions explicit and link the relevant [ADR](../adr/README.md). Avoid marking a task complete based only on generated code or a synthetic test.
