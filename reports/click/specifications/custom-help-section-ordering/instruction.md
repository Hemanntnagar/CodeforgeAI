# Custom Help Section Ordering

- Task ID `click-custom-help-section-ordering-08b803cf`
- Repository `click`
- Baseline commit `08b803cf32ceb2ae6a772c62d5da42757a897d44`
- Difficulty **easy**
- Feature category **Help Formatting**

## Problem statement

An application cannot prioritize specific sections in its help output through command configuration.

## Background

Click builds command and group help from a series of sections. Its baseline order is Usage, docstring, Positional arguments, Options, Commands (groups only), and epilog.

## Expected behavior

- Configured sections that would normally be emitted move to the front in the requested order. Remaining emitted sections follow in baseline order.
- The baseline order is Usage, docstring, Positional arguments, Options, Commands (groups only), and epilog.

## Public API requirements

- `click.Command(..., help_section_order: list[str] | None = None)` accepts the optional keyword.
- `click.Group(..., help_section_order: list[str] | None = None)` accepts the same keyword.

## Functional requirements

- Recognize the tokens Usage, Docstring, Positional arguments, Options, Commands, and Epilog case-insensitively. Arguments is an alias for Positional arguments.
- For repeated tokens or aliases for the same section, honor the first occurrence.

## Non-functional requirements

- At a fixed terminal width, the text of each emitted section is identical before and after reordering, excluding blank lines between sections.

## Acceptance criteria

- Given a group that emits all six sections and order ['commands', 'Arguments'], its help displays Commands, Positional arguments, Usage, docstring, Options, and epilog in that sequence.
- Given a standalone command and order ['Options', 'OPTIONS', 'Unknown'], help displays Options once before Usage.
- Omitting the keyword, passing None, and passing an empty list each produces identical help output.

## Error handling

- Ignore unknown strings while applying the recognized entries in the same list.

## Edge cases

- Listing Commands for a standalone command or Positional arguments for a command without documented arguments emits no heading for that absent section.

## Implementation constraints

- The option changes help section ordering only. The same argv invokes the same callback with the same parsed arguments regardless of the configured order.

## Out of scope

- Renaming emitted section headings or adding new section types.

## Backward compatibility

Help without a configured order retains the baseline text and section order at the same width.

## Working set

Work in `/app`. Relevant baseline files include `src/click/core.py`, `src/click/formatting.py`
