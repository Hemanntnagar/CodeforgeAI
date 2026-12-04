# Interactive Command Selection for Groups

- Task ID `click-interactive-command-selection-for-groups-08b803cf`
- Repository `click`
- Baseline commit `08b803cf32ceb2ae6a772c62d5da42757a897d44`
- Difficulty **medium**
- Feature category **User Experience**

## Problem statement

An interactive user cannot choose a subcommand from the group when the name is omitted or several visible names share the supplied prefix.

## Background

Click groups use explicit subcommand names to dispatch commands.

## Expected behavior

- With interactive selection enabled and both stdin and stdout attached to terminals, an omitted command makes visible subcommands eligible for selection.
- For a nonempty unresolved token that is a case-sensitive prefix of two or more visible subcommand names, offer only the matching commands. An exact match follows baseline dispatch.

## Public API requirements

- `click.Group(..., interactive_selection: bool = False)` accepts the keyword, including through `click.group()`.

## Functional requirements

- List choices by command name in ascending lexicographic order and number them from 1.
- Trim surrounding whitespace and accept a displayed index written in decimal digits or the exact displayed name. If both match, the index takes precedence.
- The selected command receives the remaining arguments after the ambiguous prefix, with the same parent context as an explicit invocation.

## Non-functional requirements

- Bypass paths perform zero reads from stdin for command selection.

## Acceptance criteria

- Given visible commands delete, deploy, and status, invoking with 'de' displays 1 for delete and 2 for deploy. Entering 2 runs deploy once.
- Given the same commands, omitting the command displays all three choices. Entering 'status' runs status once.
- Given an ambiguous prefix and either stream is a pipe, invocation raises the same `click.NoSuchCommand` as baseline without prompting.
- Given valid group-level --help, invocation displays group help with zero menu entries.

## Error handling

- If trimmed input matches neither a displayed index nor a displayed name, show a message that the choice is invalid and prompt with the same choices again before invoking any callback.
- EOF or Ctrl+C while reading a choice raises `click.Abort` before invoking any callback.

## Edge cases

- For an omitted command, one visible subcommand runs directly without prompting. Zero visible subcommands preserve the baseline missing-command path.
- An explicit hidden command is still callable by exact name and never appears in the menu.
- A prefix with zero or one visible match follows baseline resolution.

## Implementation constraints

- The menu contains only visible commands eligible for the current invocation. Hidden names are absent from the displayed choices.

## Out of scope

- Fuzzy matching, unique-prefix dispatch, and changes to shell completion.

## Backward compatibility

When disabled, with chain=True, or during resilient parsing, selection is bypassed and invocation follows baseline behavior. An interactive eligible selection precedes implicit no-argument help.

## Working set

Work in `/app`. Relevant baseline files include `src/click/core.py`, `src/click/termui.py`, `src/click/decorators.py`
