# Custom ParamType for Environment Variable Parsing

- Task ID `click-custom-paramtype-for-environment-variable-parsing-08b803cf`
- Repository `click`
- Baseline commit `08b803cf32ceb2ae6a772c62d5da42757a897d44`
- Difficulty **medium**
- Feature category **Parameter Types**

## Problem statement

A custom type cannot distinguish raw environment text from values supplied through other input sources during conversion.

## Background

Click supports environment-backed parameters and lets types customize their conversion.

## Expected behavior

- For a non-flag, non-count parameter whose winning input is a nonempty environment variable, an overriding hook receives the full string before splitting. Its return value goes to the parameter callback.
- Existing types without a custom environment converter retain baseline splitting, arity, and flag behavior, including envvar_list_splitter.

## Public API requirements

- `click.ParamType.convert_envvar(self, value, param, ctx)` takes a str, a `click.Parameter` or None, and a `click.Context` or None, and returns the converted value.

## Functional requirements

- A direct call to the base hook returns the same value as convert with the same input, parameter, and context.
- An overriding hook for a repeated or fixed-arity parameter returns its complete tuple in the same shape as baseline conversion. Its returned elements are not converted again.
- A chosen environment value remains identified as ENVIRONMENT by `click.Context.get_parameter_source`.

## Non-functional requirements

- For one parameter resolution with a custom hook and a chosen environment value, the hook is invoked once regardless of tuple length.

## Acceptance criteria

- With environment text 'a:b', a custom repeated-option hook receives 'a:b' and can return ('a', 'b') directly to the callback even when the type's existing splitter is whitespace.
- Given both a CLI value 'argv' and a nonempty environment value, the CLI converter receives 'argv' and the environment hook is never called.
- Given empty or absent environment text and a configured default, the command receives the converted default without an environment-hook call.
- A custom hook raising `click.BadParameter` for a nonempty selected environment value produces a parameter error even when a default exists.

## Error handling

- Propagate `click.BadParameter` from the hook through normal Click parameter error reporting. Under standalone invocation it exits with status 2.
- For a parameter with fixed nargs greater than 1, each returned tuple of values must contain exactly nargs elements. An arity mismatch raises `click.BadParameter`.

## Edge cases

- Both explicit envvar names and auto_envvar_prefix supply raw text to the hook when resolved as the winning source.
- A successful custom conversion may return an empty tuple for a repeated option and the source remains ENVIRONMENT.

## Implementation constraints

- The feature changes environment conversion only. CLI input, prompts, default-map values, and regular defaults continue through their baseline conversion paths.

## Out of scope

- Changing flag activation rules or adding built-in types. Custom environment conversion for flag and count options is outside this task.

## Backward compatibility

Types that override only convert receive the same input values as on the baseline, for environment and other sources.

## Working set

Work in `/app`. Relevant baseline files include `src/click/types.py`, `src/click/core.py`, `src/click/parser.py`
