# Roadmap

## Next: work with any database and any client application

Standing goal set by Harsha on 2026-12-28. The runner should not depend on one database vendor or on one kind of client. A client is the application that uses the database, whatever its language, framework or migration tool. Today only PostgreSQL works, with two Django apps.

We want outside contributors to help build this. They need stable interfaces and a clear test for "done", so work in this order. Only checked items are done.

### Shared groundwork

- [x] **Choose the license** before accepting outside code: [Apache-2.0](../LICENSE).
- [ ] **Make SQL parsing replaceable.** [`pglast`](guides/pglast.md) parses only PostgreSQL. It is also GPL-licensed, which matters to anyone distributing a build that includes it.
- [ ] **Replace `pglast` later** with a permissively licensed alternative, after tests show parity in behavior and guards. See the [replacement scope](guides/pglast.md#replacement-scope).
- [x] **State the goal in the README** and ask for help with it.

### Databases

- [ ] **Widen the [database interface](../migproto/databases/base.py)**, with PostgreSQL still passing every test. Cover creating and dropping run databases, seeding, column details, connection errors, SQL parsing and the safety guards.
- [ ] **Let each database declare what it supports**, such as undoing schema changes in a transaction. Report anything unsupported as "not checked", never as a pass.
- [ ] **Write one shared test suite** that every database adapter must pass, including known-good and known-bad plans.
- [ ] **Prove it with MySQL on the Tickets app.** Most MySQL schema changes cannot be rolled back in a transaction, so it tests the interface properly.
- [ ] **Open one contributor issue per further database**, such as MariaDB, SQL Server and Oracle, each with the shared suite as its acceptance test.

### Client applications

The [client interface design](design/client-interface.md) is proposed and awaiting review.

- [ ] **Define the client interface.** Cover starting and stopping the old and new versions, a health check, seeding, and the create, read and update requests the checks need. Use plain commands and HTTP, so a client can be written in any language.
- [ ] **Move Saleor and Tickets behind it**, with every existing test still passing.
- [ ] **Make the migration tool replaceable.** Widen [`MigrationEngine`](../migproto/runner/migration_engine.py) beyond Django, starting with migrations that are plain SQL files.
- [ ] **Write one shared test suite** that every client must pass, including known-good and known-bad plans.
- [ ] **Prove it with a small client that does not use Django**, on PostgreSQL. Change one thing at a time: do not combine the first new client with the first new database.
- [ ] **Open one contributor issue per further framework or migration tool**, such as Rails, Prisma, Alembic and Flyway.

### What waits

Saleor, the strict checks, the dry run and the agents stay on PostgreSQL until this works. Changes to `migproto/**/*.py` alter the code digest of Phase 9, which is paused. Its offline check must be repeated before it resumes.

## Branches and releases

- [ ] **Make `dev` the main branch for contributions, starting with the next release (`v0.1.0`).** Until then, pull requests go to `main`. When switching, update the [contributing guide](../CONTRIBUTING.md), [pull request template](../.github/PULL_REQUEST_TEMPLATE.md), [Dependabot settings](../.github/dependabot.yml) and [AGENTS.md](../AGENTS.md). Also decide whether to make `dev` the default branch on GitHub, so new pull requests target it automatically.

## Alongside it: the research question

Can agents use execution results to repair migrations reliably on a small inference budget? The [research tracker](../research/decisions/adaptive-migration-review.md) records what is built, what was tested and what comes next. New contributors can start with the [research hypotheses](guides/contributing.md#research-hypotheses).
