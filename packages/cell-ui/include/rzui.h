#ifndef RINZU_TERMINAL_RZUI_H
#define RINZU_TERMINAL_RZUI_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define RZUI_ABI_VERSION 1u
#define RZUI_MAX_INPUT_BYTES 1024u
#define RZUI_API __attribute__((visibility("default")))

typedef struct rzui_session rzui_session;
typedef struct rzui_frame_builder rzui_frame_builder;

enum rzui_status {
  RZUI_OK = 0,
  RZUI_AGAIN = 1,
  RZUI_CLOSED = 2,
  RZUI_INVALID = -1,
  RZUI_NO_PANE = -2,
  RZUI_IO_ERROR = -3,
  RZUI_PROTOCOL_ERROR = -4,
  RZUI_NO_MEMORY = -5,
  RZUI_PENDING = -6,
  RZUI_STALE_VIEWPORT = -7,
  RZUI_PANE_BUSY = -8,
  RZUI_TIMEOUT = -9
};

enum rzui_event_kind {
  RZUI_VIEWPORT = 1,
  RZUI_FRAME_RESULT = 2,
  RZUI_INPUT = 3
};

enum rzui_input_kind {
  RZUI_KEY_DOWN = 6,
  RZUI_KEY_UP = 7,
  RZUI_POINTER_DOWN = 8,
  RZUI_POINTER_UP = 9,
  RZUI_POINTER_MOVE = 10,
  /* The original down frame is supplied. No release coordinates are valid. */
  RZUI_POINTER_CANCEL = 11,
  /* Only after opting in with a layered frame. */
  RZUI_SCROLL_UP = 12,
  RZUI_SCROLL_DOWN = 13
};

enum rzui_panel_edge { RZUI_RIGHT = 1, RZUI_BOTTOM = 2 };

enum rzui_panel_flag {
  RZUI_PANEL_PIXELS = 1,
  RZUI_PANEL_HIDDEN = 2,
  RZUI_PANEL_LAYERS = 4
};

enum rzui_style {
  RZUI_BOLD = 1,
  RZUI_DIM = 2,
  RZUI_ITALIC = 4,
  RZUI_UNDERLINE = 8
};

typedef struct rzui_viewport {
  uint32_t generation, columns, rows, max_frame_bytes;
} rzui_viewport;

typedef struct rzui_rect {
  uint32_t column, row, columns, rows;
} rzui_rect;

typedef struct rzui_run {
  uint32_t row, column, columns;
  uint32_t foreground, background, attributes;
  const char *text;
  size_t text_bytes;
} rzui_run;

typedef struct rzui_input {
  uint32_t kind, key_code, modifiers, column, row, text_bytes;
  uint8_t text[RZUI_MAX_INPUT_BYTES];
} rzui_input;

typedef struct rzui_event {
  uint32_t kind, frame_id, accepted;
  rzui_viewport viewport;
  rzui_input input;
} rzui_event;

RZUI_API uint32_t rzui_abi_version(void);
RZUI_API const char *rzui_status_string(int32_t status);

/* Open the foreground pane of the enclosing terminal. NULL shell selects the
   terminal's default. Arguments are the shell's UTF-8 arguments after argv[0].
 */
RZUI_API int32_t rzui_open(const char *shell, const char *const *arguments,
                           size_t argument_count, rzui_session **out);

/* Open the foreground pane with the terminal's default shell and arguments. */
RZUI_API int32_t rzui_open_default(rzui_session **out);

/* Reserve columns on the right or rows at the bottom (1..255). The original
   foreground PTY stays visible and focused. Only submit frames without a
   shell. A peer that cannot open a panel closes before RZUI_VIEWPORT. */
RZUI_API int32_t rzui_open_panel(uint32_t edge, uint32_t cells,
                                 rzui_session **out);

/* Read after RZUI_VIEWPORT. Wait for the next viewport while hidden. */
RZUI_API uint32_t rzui_panel_flags(const rzui_session *session);

/* Borrow for readiness notification only. Do not read, close or retain. */
RZUI_API int32_t rzui_read_descriptor(const rzui_session *session);

/* Drive the transport and receive one event. Zero milliseconds polls.
   An expired wait returns RZUI_AGAIN. Sessions have one calling thread. */
RZUI_API int32_t rzui_next(rzui_session *session, int32_t timeout_ms,
                           rzui_event *event);

/* Offer a complete frame for the given viewport. Runs are in row/column order.
   Colors are 0xRRGGBB. Zero text bytes fill the run with its background. UTF-8
   runs specify their display columns. A NULL shell rectangle uses the whole
   pane for the UI. The library copies the runs and their text before returning.
   Pump rzui_next until the frame result to send the body on the terminal's
   grant. */
RZUI_API int32_t rzui_submit(rzui_session *session, uint32_t generation,
                             const rzui_rect *shell, const rzui_run *runs,
                             size_t count, uint32_t *frame_id);

/* Offer one complete image on a panel advertising RZUI_PANEL_PIXELS.
   Tightly packed, top row first, straight-alpha sRGB RGBA8. Each dimension
   must be 1..8192. The 16-byte body prefix counts against max_frame_bytes.
   On success the caller may reuse the buffer. Drive rzui_next as for cells. */
RZUI_API int32_t rzui_submit_pixels(rzui_session *session, uint32_t generation,
                                    uint32_t width, uint32_t height,
                                    const uint8_t *rgba, size_t bytes,
                                    uint32_t *frame_id);

/* A reusable builder for callers that add runs individually. Create returns
   NULL on allocation failure. Begin clears the previous frame on success and
   sets upper bounds for the run count and total UTF-8 byte length. Runs can
   have zero text bytes. Add copies its input text before returning. */
RZUI_API rzui_frame_builder *rzui_frame_create(void);
RZUI_API void rzui_frame_destroy(rzui_frame_builder *builder);
RZUI_API int32_t rzui_frame_begin(rzui_frame_builder *builder, size_t runs,
                                  size_t text_bytes);
RZUI_API int32_t rzui_frame_add(rzui_frame_builder *builder, uint32_t row,
                                uint32_t column, uint32_t columns,
                                uint32_t foreground, uint32_t background,
                                uint32_t attributes, const uint8_t *text,
                                size_t text_bytes);

/* Offer the accumulated runs under the same rules as rzui_submit. Submit
   copies the frame, so the builder can be reused or destroyed immediately.
   The builder retains its content for retries after RZUI_AGAIN or RZUI_PENDING.
   Like a session, a builder has one calling thread. */
RZUI_API int32_t rzui_frame_submit(rzui_session *session, uint32_t generation,
                                   const rzui_rect *shell,
                                   const rzui_frame_builder *builder,
                                   uint32_t *frame_id);

RZUI_API void rzui_close(rzui_session *session);

/* Submit an RGBA image and a foreground cell frame as a single panel frame.
   Requires RZUI_PANEL_PIXELS | RZUI_PANEL_LAYERS. The shell is always empty.
   Opts in to scroll events and normalized pointer positions on that panel.
   Pointer key_code holds x in the low 16 bits and y in the high 16 bits,
   relative to the displayed image. column and row still identify the cell.
   Wheel events have no coordinates. Use the displayed selection only. */
RZUI_API int32_t rzui_frame_submit_layers(rzui_session *session,
                                          uint32_t generation, uint32_t width,
                                          uint32_t height, const uint8_t *rgba,
                                          size_t bytes,
                                          const rzui_frame_builder *builder,
                                          uint32_t *frame_id);

#ifdef __cplusplus
}
#endif

#endif
