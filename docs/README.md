# Lumio engineering index

Start with [project status](STATUS.md) and the [product requirements](00-project/PRD.md). The [historical baseline](LUMIO_PROJECT_CONTEXT.md) preserves the original planning assumptions in English. Later owner decisions take precedence. Drafts and experiments do not authorize production work.

**Repository language:** English throughout documentation and code. See the [contributor instructions](../AGENTS.md).

| Topic | Reference |
|---|---|
| Release scope | [Owner decisions](00-project/SCOPE.md) records all 40 answers and their delivery stages. |
| Policies | [Audience and lifecycle design](02-architecture/POLICIES.md) covers ratings, channels, language, and retention. |
| Viewing experience | [Discovery and continuous viewing](07-frontend/PRODUCT_DIRECTION.md) defines home layouts, channels, and proposed interaction rules. |
| Domain | [Domain model](03-domain/DOMAIN_MODEL.md) defines ownership and stable identities. [Transitions](03-domain/TRANSITIONS.md) describes transaction and recovery rules. |
| Database | [Logical ERDs and transactions](04-design/DATABASE_DESIGN.md), [physical handoffs](04-design/PHYSICAL_HANDOFFS.md), [data dictionary](04-design/DATA_DICTIONARY.md), and [database validation](specifications/DATABASE_REVIEW.md) |
| Design review | [Domain review](specifications/DOMAIN_REVIEW.md) maps requirements to tests and database design inputs. |
| Commerce | [Transactions and entitlements](03-domain/COMMERCE.md) covers individual titles, collections, subscriptions, memberships, points, and manual settlement. |
| Acceptance | [Business scenarios](specifications/BUSINESS.md) covers submissions, purchases, playback, and settlement. |
| Architecture | [High-level design](02-architecture/HLD.md) defines ownership, trust boundaries, publication, and playback checks. |
| API contracts | [Design](04-design/API_DESIGN.md), [client](04-design/contracts/client.openapi.yaml), [staff](04-design/contracts/staff.openapi.yaml), [internal](04-design/contracts/internal.openapi.yaml), [events](04-design/contracts/events.schema.json), and [review](specifications/API_REVIEW.md) |
| Authorization | [Decision rules](06-security/AUTHORIZATION.md), [action matrix](06-security/ACTIONS.csv), and [validation](specifications/AUTHORIZATION_REVIEW.md) |
| Security | [Threat model](06-security/THREAT_MODEL.md) lists risks, proposed owners, tests, and residual exposure. |
| Capacity | [Capacity model](11-budget/CAPACITY.md) estimates import, growth, encoding, and moderation workloads. |
| Research | [Feasibility](01-research/FEASIBILITY.md) records framework, distribution, pricing, and local findings. |
| Engineering | [Repository layout and coding rules](13-development/ENGINEERING.md), [verification strategy](09-testing/STRATEGY.md) and [ordered development tasks](specifications/IMPLEMENTATION.md) |
| Local foundation | [TASK-28 owner acceptance record](specifications/TASK_28_ACCEPTANCE.md) |
| Identity and sessions | [TASK-29 independent review handoff](specifications/TASK_29_HANDOFF.md) |
| Delivery | [Week one](specifications/WEEK_01.md) defines isolated experiments, dependencies, and acceptance criteria. |
| Implementation planning | [Architecture and security review](specifications/ARCHITECTURE_REVIEW.md) records findings, ADR proposals and remaining evidence. |
| Decisions | [ADR register](adr/README.md) lists alternatives and evidence required. |

OQ and SEC retain the baseline numbering. REQ identifies a requirement, DES a design hypothesis, TASK a work item, and TEST an acceptance test.
