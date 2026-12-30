# Proposal: specialists that try to break a plan

Status: **proposal, 2026-12-25. Not implemented, not tested.** No claim is made that it helps.

## Problem

Every swarm planner has the same job, to write a whole plan. Its focus is only a hint about where
to look hardest. Nothing makes sure that each kind of failure is examined, and planners on one
model can all miss the same one.

## Idea

Separate writing plans from attacking them.

1. **Planners** write complete plans, as now.
2. **Specialists** each own one kind of failure and try to break the leading plan.
3. **Each finding must be a test:** a short list of writes and reads. Code runs it on a throwaway
   database and works out what each read should return. A finding counts only if the test really
   fails.
4. The planners repair the plan using the failures that were shown to be real. Then it goes to the
   runner.

| Specialist | Question it must answer with a test |
|---|---|
| Old writes | Is a value written by the old version visible to the new one? |
| New writes | Is a value written by the new version visible to the old one? |
| Existing rows | Does any row that already exists lose or change its value, or block a stage? |
| New rows | Can each version still create a customer at every stage? |
| Undo | Can the deployment be reversed before the old version is retired? |
| Goal | Is the requested change really in effect at the end? |

The last two are left out of the first version. Code cannot work out the right answer for them from
writes and reads alone. The runner already checks undo when a plan includes a rollback check.

## Why it might help

- Finding one flaw is a smaller task than writing a whole correct plan.
- A finding is checked by running it, so a wrong one costs tokens but cannot mislead the planners.
- Every listed kind of failure gets looked at in every review.

## Why it might not

- The dry run already tests many of these without a model. Specialists only add value where it is
  blind.
- All specialists share one model, so they can share a blind spot. Nothing guarantees that every
  case is found.
- A test can still ask for something the change does not promise. It then fails on a good plan and
  starts a needless repair.
- It costs up to six more calls per round.

## How to test it

See the [historical plan for steps and decision rules](https://github.com/harsha711/MigrationLab/blob/1959374/research/history/superpowers/plans/2026-12-25-swarm-specialists.md).

1. **Without a full batch:** give the specialists saved plans with known runner verdicts. Measure
   how many bad plans they break that the dry run called clean, and how often they break good ones.
   The current dry run already flags every bad plan among those it was tuned on, so this needs new
   plans.
2. **Only if that shows a gain:** compare it with `solo` and swarm version 2 at equal token
   budgets, on scenarios not used while designing it.
