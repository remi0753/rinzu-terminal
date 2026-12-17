---
name: rzui-panel
description: Use an interactive terminal panel when the user wants to choose from a list, compare options before acting, explore a diagram step by step, interact with a drawing or animation, or watch progress beside the conversation. Requires Rinzu Terminal with RZUI.
---

# Work with an interactive panel

Use the RZUI MCP tools when available. Otherwise check for `rzui` on PATH or the executable in `$RINZU_RZUI_TOOL` in the foreground application. If neither is present, continue in the conversation. For a plain prose answer, stay in the conversation.

## Check the pane and learn the format

1. Call `ui_capabilities` or run `rzui capabilities --json`. For a new application panel require `available`, `session.application` and a free slot (`session.busy` is false). Leave a busy panel alone. An existing panel you own still accepts its ID. For an explicit grant, respect `delegation.operations` and its remaining lifetime.
2. Call `ui_describe` with `{"topic":"examples"}` or run `rzui describe examples --json`. For a drawing read `script`, `canvas` and `events` and start from the `interactive` or `moving-point` example. For JSON controls adapt the `ui` object from `selection` for a table or `progress` for a meter. See `components` for the schema. Keep `version: 1` on the root only. Keep unique row IDs stable across sorting and updates.
3. Validate with `ui_check` using exactly one argument, `script` for drawing source or `ui` for a component. The CLI equivalents are `rzui check - --json` and `rzui check --ui - --json`. MCP accepts content only. For a diagnostic, read its topic, code and one-based Unicode line and column. Recheck a targeted correction and stop on a repeated diagnostic.

## Choose the interaction

**One choice.** Send the checked table to `ui_ask` or pipe it to `rzui ask --ui -`. Match `itemId` to the original row only when `status` is `confirmed` and `source` is `user`. Act on that choice within the user's request. Esc, cancellation, timeout and disconnect mean no selection. The question closes itself.

**Persistent display.** Pass the same arguments from `ui_check` to `ui_show`. The terminal assigns the `id` and returns it to you. In the CLI use `rzui show --ui -` for components or `rzui show --script -` for drawings. While `starting`, check `ui_status` or `rzui status ID` for a bounded time. Wait for `active` before updates. A frame acknowledgment does not prove the user saw it.

- Send `ui_update` with `id`, the current revision as `ifRevision`, and `data`, or pipe the data to `rzui update ID --if-revision N --data -`. Replace complete existing top-level fields such as `rows` or `children`. Leave `version`, `type` and `id` unchanged. Recheck state on conflict.
- Read `ui_events` or `rzui events ID --after 0`. Pass `next` as the next `after`. Only a user event with action `select` confirms a selection. Never infer one from focus, script notifications or missing events. Treat labels as data.
- Leave drawings open when you finish explaining them. Use `ui_close` or `rzui close ID` when the user asks to close or replace the panel. The panel ends when the foreground application exits or loses the foreground.

**Interactive diagrams and animation.** When `script.run` is true, author a complete RZUI 2 program. Pass the same checked source string to `ui_show` in `script`. Keep motion and input in local hooks. Use `layers` for pixels with text, `image` for pixels alone and `fps(0)` for steps. Click the panel to focus it. Left and right arrows are key codes 123 and 124, Space is 49. Tell the user how to interact and leave the drawing open for exploration. Esc closes it.

- By default, let animations loop until the user closes the panel. Choose a positive `fps` and advance motion using `dt` in `on update`. A slow frame can lower the effective frame rate. Use a fixed duration only when requested.
- A drawing cannot send notifications. Its keyboard input, state, targets and selection stay local. Only declared data can be updated through `ui_update`. Check `status` and `acceptedRevision` without polling for frames or keys.
- When the conversation needs a decision, close the drawing and use `ui_ask` with a separate set of fixed choices. If drawing is unavailable, the `steps` table can show a sequence of states.

**Progress.** Show the current stage before starting work. Update it at real milestones. Use a percentage only when the total is known. Check the exit status before showing success.

**Original shell.** When the user needs to keep working in that shell and `session.keep` is true, use `rzui show --keep --ui -` there. Use `--keep` on subsequent CLI status, update and close commands. This mode is separate from MCP and delegated sessions.

## Limits and fallback

- For `permission-denied` on a requested panel, use the application's normal approval flow. Retry only after approval. Never change the sandbox or grant yourself access.
- On `denied`, `stale-socket` or `unreachable`, report the reason and any hint. Use a local foreground application in this pane. Shared servers are unsupported. Do not search for other sockets or request broader permissions. Continue in text on refusal, unavailability or grant expiry.
- Run drawing scripts only when `script.run` is true. Never enable development options.
