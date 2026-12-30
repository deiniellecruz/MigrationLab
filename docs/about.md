# What is MigrationLab?

**MigrationLab tests a database change before it reaches real users. It runs the old and new versions of an app together on a throwaway database and shows what breaks.**

## The problem

Apps change how they store data all the time. Say a team renames a column from `name` to `full_name`.

Large apps are not updated all at once. For a few minutes, some servers run the old code and some run the new code, all using the same database. The old code still looks for `name`. If that column is gone, users see errors, even though the database change itself "succeeded".

The safe way is to go in small steps: add the new column, copy the data, update the app, stop the old version, and only then remove the old column. It is easy to get one of those steps wrong.

## What MigrationLab does

1. It takes a step-by-step plan, written by a person or an AI model.
2. It runs the plan on a real but disposable database, with both app versions running.
3. After each step, it checks that both versions can still read and save data, and that nothing was lost.
4. It gives a pass or a fail, with a record of what happened.

If an AI model wrote the plan, it sees what failed and can try again. **The model never decides whether its own plan passed.** Only the test results do.

## Where it stands

- It works today with PostgreSQL and two Django apps: Saleor, a large open-source app, and a small example called Tickets.
- An AI model has handled two easier changes well. It has not yet solved a harder one, merging duplicate users.
- It is a research project, not a tool for production databases. A pass covers only what was tested.

## What comes next

We want it to work with any database and any kind of app, and we are looking for help. See the [roadmap](roadmap.md).

## See it for yourself

Watch the [3-minute demo](demo/migrationlab-demo.mp4), or follow [one real run](guides/walkthrough.md) from failure to repair.
