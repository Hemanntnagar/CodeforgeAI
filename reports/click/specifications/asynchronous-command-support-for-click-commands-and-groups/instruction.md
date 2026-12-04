# Asynchronous Command Support for Click Commands and Groups

- Task ID `click-asynchronous-command-support-for-click-commands-and-groups-08b803cf`
- Repository `click`
- Baseline commit `08b803cf32ceb2ae6a772c62d5da42757a897d44`
- Difficulty **hard**
- Feature category **Extensibility**

## Problem statement

An async def callback produces a coroutine instead of completing the intended command behavior.

## Background

Click invokes command and group callbacks through synchronous entry points.

## Expected behavior

- A primary async command or group callback runs to completion before the caller receives its result.
- For mixed groups, the group callback completes before the selected subcommand starts. A synchronous group result callback runs after the subcommand and receives its resolved result.

## Public API requirements

- `click.command()`, `click.group()`, `click.Command.invoke`, and `click.Group.invoke` keep their synchronous calling signatures and accept primary async def callbacks.

## Functional requirements

- An async callback receives the same parsed arguments and active Click context as its synchronous counterpart, including after suspension.
- For a chained group, await each async subcommand in dispatch order and pass the ordered list of resolved results to the synchronous result callback.

## Non-functional requirements

- Each invoked async callback body executes once. Context cleanup registered for the invocation runs once after that callback finishes or raises.

## Acceptance criteria

- A callback that suspends and then prints 'done' produces 'done' before a successful CLI invocation exits with status 0.
- When standalone_mode=False, invoking an async command that returns 42 returns the integer 42.
- In a group with an async parent and sync child, output from the parent after suspension precedes output from the child. A sync parent and async child preserve the same ordering.
- A callback that raises `click.Abort` after suspension results in standalone exit status 1.

## Error handling

- An async `click.ClickException` emits its normal error text and exit code in standalone mode. In non-standalone mode it propagates unchanged.
- An ordinary Python exception in an async callback propagates to the programmatic caller as the same exception object.

## Edge cases

- Invoking a primary async callback via a synchronous entry point on a thread with a running event loop raises RuntimeError before the callback body runs and produces no unawaited-coroutine warning.

## Implementation constraints

- The feature adds no runtime dependencies and works with the baseline project's supported Python versions.

## Out of scope

- An async entry point, shared-loop guarantees across separate callbacks, and async parameter or result callbacks.

## Backward compatibility

Synchronous callbacks preserve baseline return values, exit codes, callback ordering, and exception propagation.

## Working set

Work in `/app`. Relevant baseline files include `src/click/core.py`, `src/click/decorators.py`, `src/click/__init__.py`
