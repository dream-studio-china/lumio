# ADR-011 · Separate React clients from Core

2026-12-13 · Proposed. The owner selected React for the application frontends and a backend-only Core. This supersedes the earlier Vue scaffold direction for TASK-28; it is not formal ADR acceptance or release approval.

## Decision and alternatives

Keep one repository. Build `apps/web` for viewers and creators and `apps/admin` for staff as separate React and TypeScript applications. Share dependency resolution and build checks, not application entry points. Core owns authorization and business state. It neither renders client pages nor serves bundles.

Keeping Vue would preserve the existing build work. Embedding either framework in Core would couple browser releases to the Go application. A single combined browser application would put staff code in the public build. Separate clients cost an extra build and require explicit contract compatibility, but let each surface evolve independently. The choice is about Lumio's client roadmap, not a claim of framework superiority.

## Boundaries and evidence

The [Vue browser experiment](../../research/laravel-go/phase0-browser.md) remains historical evidence only. Repeat the [client builds](../13-development/ENGINEERING.md#frontend-builds) and [Core checks](../../apps/core/README.md#build-and-check) separately. Reject missing or invalid artifacts. Review staff ingress, credentials, CSRF and origin policy before connecting either client. No business API, generated SDK, shared UI library, mobile runtime or deployment is authorized here.

## Rollback

Remove the two generated output trees and revert the frontend workspace change as a unit. Keep Core's health-only guard intact. Do not restore static delivery or publish the historical prototype as a substitute.
