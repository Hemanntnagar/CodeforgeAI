# Configurable Default Command for Groups via Context Settings

Allow developers to specify a default subcommand name in `context_settings` for `click.Group` so that invoking the group without any arguments or subcommands automatically executes the specified default subcommand instead of raising a missing command error or showing help.

## Background

Many command-line applications have a primary action that should run by default when the main group is invoked without a subcommand (e.g., `myapp` acting as an alias for `myapp status` or `myapp run`). Currently, developers must implement custom dispatching logic in the group's callback or override `invoke`. Allowing a `default_command` key in `context_settings` makes this pattern declarative and straightforward.

## Expected behavior

- When a Group defines `context_settings['default_command']` and the user invokes the group without a subcommand token, Click dispatches that subcommand with the remaining argv.
- An explicit subcommand name on the command line always overrides the default.
- When `--help` / `-h` is passed, help is shown and the default subcommand is not run.
- A `default_command` key within `context_settings` for `click.Group` is recognized and validated.
- If `default_command` is provided and no subcommand is explicitly invoked by the user, the group dispatches and executes the specified subcommand using the remaining arguments.

## Public API requirements

- click.Group
- context_settings

## Functional requirements

- Recognize `default_command` inside `context_settings` for `click.Group` instances.
- If no subcommand name is found in the invocation arguments and `default_command` is specified in `context_settings`, treat `default_command` as the invoked subcommand.
- Ensure the default subcommand receives the correct context and parameter arguments as if it had been called explicitly.

## Non-functional requirements

- Maintain high performance during group invocation and subcommand dispatching lookup.
- Ensure minimal overhead when `default_command` is not specified.

## Acceptance criteria

- A new `default_command` key or parameter is recognized within `context_settings` for `click.Group`.
- If `default_command` is provided and no subcommand is explicitly invoked by the user, the group dispatches and executes the specified subcommand using the remaining arguments.
- The default subcommand receives the correct context and parameter arguments as if it had been called explicitly.
- A test case verifies that a group configured with `context_settings={'default_command': 'run'}` correctly executes the `run` subcommand when the group is invoked without arguments.

## Error handling

- Raise `NoSuchCommand` if the configured `default_command` does not exist in the group during dispatch.
- Raise appropriate usage or missing argument errors if arguments fail validation for the default command.
- If `default_command` names a missing subcommand, raise `click.NoSuchCommand` with the configured name.

## Backward compatibility

Existing `click.Group` and `context_settings` behaviors must remain completely unchanged when `default_command` is not provided.

## Implementation constraints

- Modify `src/click/core.py` to support checking and dispatching `default_command` from `context_settings` inside `click.Group`.
- Preserve all unrelated command group behavior and formatting hooks.

## Edge cases

- The specified `default_command` does not exist in the group (should raise a `NoSuchCommand` error when invoked).
- The user provides explicit subcommands or arguments that override the default command behavior (explicitly provided subcommand takes precedence).
- Interaction with `no_args_is_help=True` or help flags where explicit command configurations or help flags take precedence over or correctly coordinate with the default command.

## Out of scope

- Adding a `default_command` parameter directly to the `click.group` decorator signature (beyond accepting it via `context_settings`).
- Automatic alias generation or fuzzy matching for default commands.

## Working set

Modify the existing project in `/app`. Files expected to change include: src/click/core.py.

Do not add unrelated features. Existing public behavior must keep working unless this task explicitly changes it.
