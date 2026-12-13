#include "rzui.h"

#include <stdbool.h>
#include <stdio.h>

int main(void) {
  rzui_session *pane = NULL;
  if (rzui_abi_version() != RZUI_ABI_VERSION) {
    fputs("Unsupported Cell UI library ABI\n", stderr);
    return 1;
  }
  int32_t status = rzui_open(NULL, NULL, 0, &pane);
  if (status != RZUI_OK) {
    fprintf(stderr, "%s\n", rzui_status_string(status));
    return 1;
  }
  rzui_frame_builder *builder = rzui_frame_create();
  if (!builder) {
    fprintf(stderr, "%s\n", rzui_status_string(RZUI_NO_MEMORY));
    rzui_close(pane);
    return 1;
  }

  const char text[] = "Hello from C    Esc to exit";
  rzui_viewport view = {0};
  bool dirty = false;
  for (;;) {
    rzui_event event;
    status = rzui_next(pane, 100, &event);
    if (status == RZUI_CLOSED)
      break;
    if (status != RZUI_OK && status != RZUI_AGAIN)
      break;
    if (status == RZUI_OK) {
      if (event.kind == RZUI_VIEWPORT) {
        view = event.viewport;
        dirty = true;
      } else if (event.kind == RZUI_INPUT &&
                 event.input.kind == RZUI_KEY_DOWN &&
                 event.input.key_code == 53) {
        break;
      } else if (event.kind == RZUI_FRAME_RESULT && !event.accepted && !dirty) {
        status = RZUI_INVALID;
        break;
      }
    }
    if (dirty) {
      uint32_t columns = sizeof(text) - 1;
      if (columns > view.columns)
        columns = view.columns;
      uint32_t id;
      int32_t submitted = rzui_frame_begin(builder, 1, columns);
      if (submitted == RZUI_OK)
        submitted = rzui_frame_add(builder, 0, 0, columns, 0xeaf3ff, 0x233b50,
                                   RZUI_BOLD, (const uint8_t *)text, columns);
      if (submitted == RZUI_OK)
        submitted =
            rzui_frame_submit(pane, view.generation, NULL, builder, &id);
      if (submitted == RZUI_OK)
        dirty = false;
      else if (submitted != RZUI_AGAIN && submitted != RZUI_PENDING) {
        status = submitted;
        break;
      }
    }
  }
  rzui_frame_destroy(builder);
  rzui_close(pane);
  if (status < 0) {
    fprintf(stderr, "%s\n", rzui_status_string(status));
    return 1;
  }
  return 0;
}
