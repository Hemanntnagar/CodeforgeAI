# Interactive Command Selection for Groups

For CLIs with a large number of subcommands, remembering exact names can be difficult. Click currently lacks an interactive selection mechanism when no command or an ambiguous prefix is provided, reducing user discoverability and requiring constant reference to help documentation.

## Background

Click groups manage multiple subcommands. Enhancing `click.Group` with an optional interactive selection capability allows users to choose commands from a numbered list when invocation is ambiguous or empty, matching modern CLI user-experience patterns.

## Expected behavior

- Interactive prompts run only on TTY stdin/stdout; non-interactive invocation falls back to the existing missing/ambiguous command error path.
- Hidden subcommands are excluded from the selectable list.
- When exactly one visible subcommand exists, execute it without prompting.
- When `interactive_selection=True` on a `click.Group` and no subcommand is provided in an interactive terminal, Click displays a numbered list of visible subcommands and prompts for selection.
- When an ambiguous prefix is provided and `interactive_selection=True`, Click displays matching visible subcommands and prompts for clarification.
- Users can select a subcommand by entering either its corresponding number or its name.
- If the terminal is non-interactive (e.g. piped input), interactive selection gracefully falls back to standard usage error reporting.

## Public API requirements

- click.Group(..., interactive_selection: bool = False)

## Functional requirements

- Add the `interactive_selection` parameter defaulting to `False` to `click.Group.__init__` and the `@click.group` decorator.
- Detect whether the terminal is interactive via `click._compat.isatty` before initiating an interactive selection prompt.
- Filter out hidden subcommands from the interactive selection list.
- Re-prompt the user with an error message when invalid input (such as out-of-range numbers, non-integers, or non-matching names) is entered.
- Execute the selected command upon successful input validation.

## Non-functional requirements

- Ensure minimal overhead on standard non-interactive command parsing when `interactive_selection=False`.
- Keep interactive prompt output clean and properly formatted using Click's standard formatting and text output utilities.

## Acceptance criteria

- Invoking a group without a subcommand when `interactive_selection=True` presents an interactive prompt and executes the user-selected command successfully.
- Providing an ambiguous prefix when `interactive_selection=True` presents matching choices and prompts for clarification.
- Pressing Ctrl+C during the interactive selection prompt raises `click.Abort`.
- Non-interactive terminal environments bypass interactive selection and raise standard missing command errors.

## Error handling

- Raise `click.Abort` when `KeyboardInterrupt` or EOF is encountered during the interactive prompt.
- Fall back to standard `UsageError` or `NoSuchCommand` when the terminal is non-interactive.

## Backward compatibility

Existing `click.Group` instances and invocations retain their default behavior because `interactive_selection` defaults to `False`.

## Implementation constraints

- Preserve all existing subcommand resolution, parsing, and context invocation behaviors for non-interactive and non-selected command paths.
- Modify only specified core, termui, and decorator files.

## Edge cases

- A group with no subcommands immediately raises a missing command or usage error rather than prompting.
- A group with only one subcommand executes it directly without prompting.
- User enters invalid input repeatedly, triggering appropriate re-prompts until valid input or cancellation occurs.

## Out of scope

- Fuzzy search algorithm implementations beyond prefix matching and numbered choice lookup.
- Custom visual themes or styling engines for the prompt list beyond standard Click echoing.

## Working set

Modify the existing project in `/app`. Files expected to change include: src/click/core.py, src/click/termui.py, src/click/decorators.py.

Do not add unrelated features. Existing public behavior must keep working unless this task explicitly changes it.
