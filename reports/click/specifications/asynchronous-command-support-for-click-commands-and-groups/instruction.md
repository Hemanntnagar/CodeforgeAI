# Asynchronous Command Support for Click Commands and Groups

Extend click.Command and click.Group to natively support asynchronous callback functions (defined with async def), allowing seamless execution of coroutine-based commands and handlers within the event loop without requiring manual asyncio.run() boilerplate inside every callback.

## Background

Modern Python applications and CLI tools frequently interact with asynchronous libraries (such as HTTP clients, database drivers, or async APIs). Currently, developers must manually wrap their asynchronous command logic using asyncio.run(), which complicates error handling, signal management, and parameter passing. Natively supporting async def callbacks in Click commands and groups removes this boilerplate and aligns Click with modern asynchronous application architectures.

## Expected behavior

- When a command callback is defined with `async def`, invoking the command runs the coroutine to completion and returns the same exit code semantics as sync commands.
- When a callback remains a normal `def`, behavior is byte-for-byte compatible with the baseline commit.
- Both click.Command and click.Group detect whether their primary callback or group callback is defined using async def via inspect.iscoroutinefunction().
- When an asynchronous command or group callback is invoked during execution, Click automatically runs the coroutine within an event loop using asyncio.run() or by integrating with the active loop.
- Context passing, parameter parsing, exception handling, and result callbacks function identically for asynchronous commands as they do for synchronous ones.

## Public API requirements

- click.Command.invoke / click.Group.invoke: transparently await coroutine callbacks.
- @click.command() and @click.group(): accept async def callables without extra wrapper boilerplate.

## Functional requirements

- Inspect command and group callbacks to determine if they are coroutine functions using inspect.iscoroutinefunction().
- Invoke coroutine callbacks within an active or newly initialized event loop using asyncio.run() or equivalent loop management.
- Preserve all existing context handling, parameter passing, and result callback execution order for both synchronous and asynchronous callbacks.

## Non-functional requirements

- Maintain full backward compatibility with all existing synchronous command and group callbacks.
- Ensure minimal overhead when detecting and invoking coroutine functions.
- Async support must not change exit codes or exception types for sync commands.

## Acceptance criteria

- click.Command and click.Group correctly identify async def callbacks using inspect.iscoroutinefunction().
- Invoking an async command executes the coroutine successfully and returns expected exit codes and output.
- A test suite successfully covers execution of async commands, async group callbacks, and mixed sync/async subcommand groups.

## Error handling

- Exceptions raised inside async callbacks, such as click.ClickException or click.Abort, must correctly propagate out of the event loop and translate into the correct CLI exit codes.
- Standard Python exceptions raised within async coroutines must be handled identically to synchronous command exceptions.

## Backward compatibility

Standard synchronous callbacks must continue to execute without any modification or behavioral regression.

## Implementation constraints

- Preserve all unrelated command parsing, help formatting, and option processing behaviors.
- Modify only the specified target files without altering unrelated core subsystems.
- Do not require callers to wrap coroutine callbacks manually when using standard synchronous entrypoints.

## Edge cases

- Invoking an asynchronous command within an already running event loop without raising loop re-entrancy failures or handling it gracefully.
- Mixing synchronous subcommands within an asynchronous parent group, and vice-versa.
- Interaction with custom context managers or scopes that span across the asynchronous invocation boundary.

## Out of scope

- Rewriting the entire Click testing runner to be asynchronous by default.
- Adding native async support for parameters or custom types outside of commands and groups.

## Working set

Modify the existing project in `/app`. Files expected to change include: src/click/core.py, src/click/decorators.py, src/click/__init__.py.

Do not add unrelated features. Existing public behavior must keep working unless this task explicitly changes it.
