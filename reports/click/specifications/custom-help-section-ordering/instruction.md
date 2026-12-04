# Custom Help Section Ordering

Currently, click generates help messages with a hardcoded section order (baseline order (Usage (including the usage line), command/group docstring, 'Positional arguments', 'Options', then epilog when present.)). Developers need a way to customize the display order of these sections to prioritize the most relevant documentation for complex CLI applications.

## Background

Click formatting relies on HelpFormatter and Command/Group help generation routines. Providing control over section ordering enhances CLI documentation flexibility without breaking existing defaults.

## Expected behavior

- When `help_section_order` is omitted or empty, Command help follows baseline order: Usage (including the usage line), command/group docstring, 'Positional arguments', 'Options', then epilog when present.
- When `help_section_order` is omitted or empty, Group help follows baseline order: Usage, docstring, 'Positional arguments', 'Options', 'Commands' (subcommands), then epilog when present.
- Only reorder help sections that are actually emitted; empty sections are skipped without error.
- Recognized section tokens are case-insensitive matches of: `Usage`, `Docstring`, `Positional arguments`, `Options`, `Commands`, `Epilog` (unknown tokens are ignored).
- Users can pass a `help_section_order` list parameter to `click.Command` and `click.Group`.
- When `help_section_order` is specified, help text sections are rendered according to the custom order.

## Public API requirements

- click.Command.__init__(..., help_section_order: list[str] | None = None)
- click.Group.__init__(..., help_section_order: list[str] | None = None)

## Functional requirements

- Add a `help_section_order` parameter to `click.Command` and `click.Group` initialization accepting a list of section name strings or None.
- When `help_section_order` is absent or None, fall back to the standard default section order (baseline order (Usage (including the usage line), command/group docstring, 'Positional arguments', 'Options', then epilog when present.)).
- Any sections present in the help output that are not explicitly mentioned in `help_section_order` must be appended to the end in their default relative order.
- Ensure that `HelpFormatter` or section-rendering mechanisms respect the reordered sequence when building help text.
- Map user-provided section names to Click's existing help sections without introducing new section titles.

## Non-functional requirements

- Do not introduce noticeable performance overhead during help text generation.
- Maintain clean and readable code structure adhering to type hints and existing style conventions.

## Acceptance criteria

- A new `help_section_order` parameter is available on `click.Command` and `click.Group`.
- Providing `help_section_order=['Arguments', 'Options']` renders arguments before options in the generated help message.
- Omitting `help_section_order` preserves the default section order (baseline order (Usage (including the usage line), command/group docstring, 'Positional arguments', 'Options', then epilog when present.)).
- Unlisted sections appear automatically at the end in their standard relative order.
- A test case demonstrates a command with options, arguments, and subcommands verifying the custom section order.

## Error handling

- Invalid types passed to `help_section_order` (such as non-list iterables where a list/sequence is expected) should raise standard TypeError or ValueError if type checks fail.
- Missing or unrecognized section names inside `help_section_order` must not raise exceptions and should gracefully be ignored.

## Backward compatibility

All existing commands and groups without `help_section_order` will continue to render using the exact default section order and formatting behavior as before.

## Implementation constraints

- Preserve all unrelated command parsing, execution, and formatting behavior.
- Modify only designated files in scope.

## Edge cases

- An empty list provided for `help_section_order` reverts entirely to the default order.
- Unknown section names in `help_section_order` are safely ignored while valid sections are processed.
- Duplicate section names in `help_section_order` are treated as unique based on their first occurrence.
- Commands or groups missing parameters or subcommands result in empty sections that do not cause rendering errors or exceptions.

## Out of scope

- Customizing section headers or renaming existing section titles.
- Adding support for custom section ordering in third-party extensions not derived from standard Command or Group.

## Working set

Modify the existing project in `/app`. Files expected to change include: src/click/core.py, src/click/formatting.py.

Do not add unrelated features. Existing public behavior must keep working unless this task explicitly changes it.
