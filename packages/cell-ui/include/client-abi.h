#ifndef RINZU_TERMINAL_CELL_UI_CLIENT_ABI_H
#define RINZU_TERMINAL_CELL_UI_CLIENT_ABI_H

#include "rzui.h"
#include <stddef.h>
#include <stdlib.h>

int32_t rzui_terminal_connect(int32_t query);
const char *rzui_terminal_attach_path(void);

rzui_session *rzui_opened_session(rzui_session *const *slot);
const uint8_t *rzui_event_data(const rzui_event *event);

void *rzui_notify_begin(int32_t fd, int32_t extra, int32_t timeout, int64_t deadline_us);
void rzui_notify_end(void *opaque);

/* The Rinzu client borrows a raw buffer and reads these macOS ABI fields. */
_Static_assert(sizeof(rzui_session *) == sizeof(void *), "pointer slot size");
_Static_assert(sizeof(rzui_event) == 1076, "event buffer size");
_Static_assert(offsetof(rzui_event, kind) == 0, "event kind");
_Static_assert(offsetof(rzui_event, frame_id) == 4, "frame id");
_Static_assert(offsetof(rzui_event, accepted) == 8, "frame result");
_Static_assert(offsetof(rzui_event, viewport.generation) == 12, "generation");
_Static_assert(offsetof(rzui_event, viewport.columns) == 16, "columns");
_Static_assert(offsetof(rzui_event, viewport.rows) == 20, "rows");
_Static_assert(offsetof(rzui_event, viewport.max_frame_bytes) == 24, "frame limit");
_Static_assert(offsetof(rzui_event, input.kind) == 28, "input kind");
_Static_assert(offsetof(rzui_event, input.key_code) == 32, "input key code");
_Static_assert(offsetof(rzui_event, input.modifiers) == 36, "input modifiers");
_Static_assert(offsetof(rzui_event, input.column) == 40, "input column");
_Static_assert(offsetof(rzui_event, input.row) == 44, "input row");
_Static_assert(offsetof(rzui_event, input.text_bytes) == 48, "input text length");
_Static_assert(offsetof(rzui_event, input.text) == 52, "input text");
_Static_assert(RZUI_MAX_INPUT_BYTES == 1024, "input text capacity");

#endif
