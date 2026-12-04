# Custom ParamType for Environment Variable Parsing

Currently, `click.ParamType` subclasses use the same `convert` method for parsing values regardless of whether the value originates from command-line arguments or environment variables. This prevents custom types from applying environment-variable-specific parsing rules, such as splitting lists using `os.pathsep` instead of space separation.

## Background

In CLI applications built with Click, options can be populated from environment variables as well as command-line arguments. Different input sources often require different syntax rules (e.g., space-separated values on the command line versus colon-separated values in an environment variable). Introducing a dedicated parsing method for environment variables allows custom parameter types to handle these differences cleanly.

## Expected behavior

- Values parsed from environment variables call `ParamType.convert_envvar`; values from argv, prompts, or Python defaults continue to call `convert`.
- The default `convert_envvar` implementation delegates to `convert` unchanged.
- Subclasses of `click.ParamType` can define a dedicated method to parse values sourced from environment variables.
- When parameter values are loaded from environment variables, the new conversion method is invoked instead of the standard `convert` method.
- When parameter values are loaded from command-line arguments, the standard `convert` method is invoked.

## Public API requirements

- click.ParamType.convert_envvar(self, value: str, param: Parameter | None, ctx: Context | None) -> _ValueT_co

## Functional requirements

- Add the `convert_envvar` method to the `click.ParamType` base class with the signature `convert_envvar(self, value: str, param: Parameter | None, ctx: Context | None) -> _ValueT_co`.
- The default implementation of `convert_envvar` in `ParamType` must call the existing `convert` method.
- Update parameter value resolution logic in `click.core` (or relevant parameter handling modules) so that environment variable values are processed via `convert_envvar`.
- Ensure command-line argument processing continues to invoke the standard `convert` method.

## Non-functional requirements

- Maintain high code readability and adhere to the existing type-annotation and docstring conventions in Click.
- Ensure minimal performance overhead during parameter processing.

## Acceptance criteria

- A new method `convert_envvar` is present on the `click.ParamType` class.
- The default `convert_envvar` implementation delegates to `convert`.
- Parameters populated from environment variables invoke `convert_envvar`.
- Parameters populated from the command line invoke `convert`.
- Custom `ParamType` subclasses can override `convert_envvar` to apply separate parsing logic (such as `os.pathsep` splitting).
- Tests verify that a custom type invokes `convert` for command-line inputs and `convert_envvar` for environment variable inputs.

## Error handling

- Conversion failures within `convert_envvar` must raise `click.exceptions.BadParameter` containing an informative error message.
- Missing or unparseable environment variables should trigger standard Click parameter validation and error propagation.

## Backward compatibility

Existing custom `ParamType` subclasses that only override `convert` will continue to function correctly because the default `convert_envvar` implementation delegates to `convert`.

## Implementation constraints

- Preserve all unrelated command-line parsing, help formatting, and shell completion behavior.
- Do not alter public signatures of existing parameter types unless required for delegation.

## Edge cases

- Environment variable strings that are empty or unset are appropriately handled by type conversions.
- Type conversion errors occurring inside `convert_envvar` correctly raise `BadParameter`.
- Interaction with parameter default values when an environment variable is present but invalid.

## Out of scope

- Changes to third-party integrations or shell completion generators unrelated to parameter type conversion.
- New built-in parameter types utilizing this feature beyond testing requirements.

## Working set

Modify the existing project in `/app`. Files expected to change include: src/click/types.py, src/click/core.py, src/click/parser.py.

Do not add unrelated features. Existing public behavior must keep working unless this task explicitly changes it.
