# Configurable Default Command for Groups via Context Settings

- Task ID `click-configurable-default-command-for-groups-via-context-settings-08b803cf`
- Repository `click`
- Baseline commit `08b803cf32ceb2ae6a772c62d5da42757a897d44`
- Difficulty **easy**
- Feature category **Commands**

## Problem statement

A group with a primary action cannot declare that action as the default through context settings.

## Background

A Click group routes remaining arguments to a named subcommand after parsing group options.

## Expected behavior

- When no tokens remain after parsing group options, dispatch the configured command before applying no_args_is_help or invoke_without_command.
- A recognized explicit command takes precedence. For an unrecognized first remaining token, dispatch the default and pass all remaining tokens to it.

## Public API requirements

- `click.Group` and `click.group()` accept `context_settings={'default_command': 'run'}`. Omitting the key or setting it to None disables default dispatch.

## Functional requirements

- The selected subcommand sees the same parent context, invoked subcommand name, and arguments as in an equivalent explicit invocation.
- A group-level help flag recognized by the group displays group help and bypasses default dispatch.

## Non-functional requirements

- The caller's context settings mapping remains equal to its initial contents after invocation.

## Acceptance criteria

- Given default 'run' and no remaining tokens, invocation executes run once even when no_args_is_help is True.
- Given a default run that takes one positional argument, invoking the group with 'report.txt' yields the same argument and context as invoking 'run report.txt'.
- Given default 'run' and explicit registered command 'status', invocation executes status and never executes run.
- Invoking with the group help flag displays group help and invokes neither callback.

## Error handling

- If fallback selects a missing configured name, raise `click.NoSuchCommand` identifying that name.
- At group construction, a non-string value other than None raises TypeError. An empty string raises ValueError.
- Invalid arguments to a selected default subcommand produce the same error as an explicit invocation with those arguments.

## Edge cases

- Options belonging only to the default command may follow a group-level -- separator. Before the separator, unrecognized group options produce baseline parse errors.
- A child group with no default setting retains its baseline behavior even if its parent sets a default.

## Implementation constraints

- When chain=True, a configured default is rejected with ValueError at group construction.

## Out of scope

- Changing command-name matching, completion candidates, or the behavior of chained dispatch.

## Backward compatibility

Groups without a configured default retain baseline dispatch, help, and parse errors for the same argv.

## Working set

Work in `/app`. Relevant baseline files include `src/click/core.py`
