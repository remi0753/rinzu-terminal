#include "rzui.h"
#include "cell_ui_socket.h"

#include <errno.h>
#include <poll.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

enum {
  header_bytes = 12,
  frame_header_bytes = 18,
  run_header_bytes = 17,
  max_frame_bytes = 1048576,
  max_open_bytes = 4096,
  input_header_bytes = 24,
  max_event_bytes = input_header_bytes + RZUI_MAX_INPUT_BYTES,
  connecting_timeout_ms = 1000,
  record_open = 1,
  record_viewport = 2,
  record_offer = 3,
  record_grant = 4,
  record_frame = 5,
  record_result = 6,
  record_input = 7,
  record_closed = 8,
  record_open_panel = 9,
  record_pixels = 10,
  record_panel_viewport = 11,
  record_layers = 12,
  handled_grant = 3
};

struct rzui_session {
  int reader, writer;
  rzui_viewport viewport;
  uint32_t last_frame, pending;
  bool granted, panel;
  uint32_t panel_flags;
  uint8_t *frame;
  size_t frame_bytes, frame_capacity, sent;
  uint8_t incoming[header_bytes + max_event_bytes];
  size_t received;
};

struct rzui_frame_builder {
  rzui_run *runs;
  char *text;
  size_t run_capacity, text_capacity;
  size_t run_limit, text_limit;
  size_t run_count, text_used;
  bool begun;
};

static int64_t monotonic_ms(void) {
  return (int64_t)(clock_gettime_nsec_np(CLOCK_UPTIME_RAW) / 1000000);
}

static int32_t wait_for(struct pollfd *fds, nfds_t count, int64_t deadline) {
  for (;;) {
    int64_t remaining = deadline - monotonic_ms();
    int result = poll(fds, count, remaining > 0 ? (int)remaining : 0);
    if (result >= 0)
      return result ? RZUI_OK : RZUI_AGAIN;
    if (errno != EINTR)
      return RZUI_IO_ERROR;
    if (remaining <= 0)
      return RZUI_AGAIN;
  }
}

static uint32_t word(const uint8_t *bytes) {
  return (uint32_t)bytes[0] | (uint32_t)bytes[1] << 8 |
         (uint32_t)bytes[2] << 16 | (uint32_t)bytes[3] << 24;
}

static void put16(uint8_t *bytes, uint32_t value) {
  bytes[0] = (uint8_t)value;
  bytes[1] = (uint8_t)(value >> 8);
}

static void put32(uint8_t *bytes, uint32_t value) {
  put16(bytes, value);
  put16(bytes + 2, value >> 16);
}

static void header(uint8_t *data, uint32_t kind, uint32_t size) {
  memcpy(data, "RZUI", 4);
  put16(data + 4, 1);
  put16(data + 6, kind);
  put32(data + 8, size);
}

static bool would_block(void) {
  return errno == EAGAIN || errno == EWOULDBLOCK;
}

static int32_t write_status(void) {
  return errno == EPIPE || errno == ECONNRESET ? RZUI_CLOSED : RZUI_IO_ERROR;
}

static ssize_t write_packet(int fd, const uint8_t *bytes, size_t size) {
  ssize_t written;
  do {
    written = write(fd, bytes, size);
  } while (written < 0 && errno == EINTR);
  return written;
}

static int32_t write_before_deadline(int fd, const uint8_t *bytes,
                                     size_t remaining, int64_t deadline) {
  while (remaining) {
    ssize_t written = write_packet(fd, bytes, remaining);
    if (written > 0) {
      bytes += (size_t)written;
      remaining -= (size_t)written;
    } else if (written < 0 && would_block()) {
      struct pollfd output = {.fd = fd, .events = POLLOUT};
      int32_t status = wait_for(&output, 1, deadline);
      if (status != RZUI_OK)
        return status == RZUI_AGAIN ? RZUI_TIMEOUT : status;
    } else {
      return written < 0 ? write_status() : RZUI_IO_ERROR;
    }
  }
  return RZUI_OK;
}

static int32_t attach(const char *path, int pipes[2], int64_t deadline) {
  int socket = rzui_socket_open();
  if (socket < 0)
    return RZUI_IO_ERROR;
  int native = rzui_socket_connect(socket, (const uint8_t *)path, strlen(path));
  int32_t status = RZUI_NO_PANE;
  if (native == 0) {
    status =
        write_before_deadline(socket, (const uint8_t *)"RZUI\x01", 5, deadline);
    while (status == RZUI_OK) {
      native = rzui_socket_receive_pipes(socket, pipes);
      if (native != 0) {
        switch (native) {
        case 1:
          status = RZUI_OK;
          break;
        case -EACCES:
          status = RZUI_NO_PANE;
          break;
        case -EBUSY:
          status = RZUI_PANE_BUSY;
          break;
        case -EPROTO:
          status = RZUI_PROTOCOL_ERROR;
          break;
        default:
          status = RZUI_IO_ERROR;
        }
        break;
      }
      struct pollfd input = {.fd = socket, .events = POLLIN};
      status = wait_for(&input, 1, deadline);
      if (status == RZUI_AGAIN)
        status = RZUI_TIMEOUT;
    }
  }
  close(socket);
  return status;
}

static size_t launch(uint8_t *body, const char *shell,
                     const char *const *arguments, size_t count) {
  size_t path = shell ? strnlen(shell, max_open_bytes) : 0;
  if ((shell && shell[0] != '/') || path > max_open_bytes - 4 || count > 32 ||
      (count && (!shell || !arguments)))
    return 0;
  put16(body, (uint32_t)path);
  put16(body + 2, (uint32_t)count);
  if (path)
    memcpy(body + 4, shell, path);
  size_t used = 4 + path;
  for (size_t i = 0; i < count; ++i) {
    if (!arguments[i] || used + 2 > max_open_bytes)
      return 0;
    size_t available = max_open_bytes - used - 2;
    size_t length = strnlen(arguments[i], available + 1);
    if (length > available)
      return 0;
    put16(body + used, (uint32_t)length);
    memcpy(body + used + 2, arguments[i], length);
    used += 2 + length;
  }
  return used;
}

uint32_t rzui_abi_version(void) { return RZUI_ABI_VERSION; }

const char *rzui_status_string(int32_t status) {
  switch (status) {
  case RZUI_OK:
    return "success";
  case RZUI_AGAIN:
    return "the connection is waiting for I/O";
  case RZUI_CLOSED:
    return "the Cell UI connection closed";
  case RZUI_INVALID:
    return "invalid Cell UI arguments or frame layout";
  case RZUI_NO_PANE:
    return "run this command in a foreground Rinzu Terminal pane";
  case RZUI_IO_ERROR:
    return "Cell UI I/O failed";
  case RZUI_PROTOCOL_ERROR:
    return "invalid response from the Cell UI protocol";
  case RZUI_NO_MEMORY:
    return "could not allocate a Cell UI buffer";
  case RZUI_PENDING:
    return "a frame is already in flight";
  case RZUI_STALE_VIEWPORT:
    return "wait for the current viewport and rebuild the frame";
  case RZUI_PANE_BUSY:
    return "the pane already has a Cell UI connection";
  case RZUI_TIMEOUT:
    return "the Cell UI connection timed out";
  default:
    return "unknown Cell UI status";
  }
}

static int32_t connect_client(uint8_t *request, size_t size, uint32_t kind,
                              rzui_session **out) {
  const char *path = getenv("RINZU_UI_SOCKET");
  if (!path || !*path)
    return RZUI_NO_PANE;
  int pipes[2];
  int64_t deadline = monotonic_ms() + connecting_timeout_ms;
  int32_t status = attach(path, pipes, deadline);
  if (status != RZUI_OK)
    return status;
  rzui_session *session = calloc(1, sizeof(*session));
  if (!session) {
    close(pipes[0]);
    close(pipes[1]);
    return RZUI_NO_MEMORY;
  }
  session->reader = pipes[0];
  session->writer = pipes[1];
  session->panel = kind == record_open_panel;
  header(request, kind, (uint32_t)size);
  status = write_before_deadline(session->writer, request, header_bytes + size,
                                 deadline);
  if (status != RZUI_OK) {
    rzui_close(session);
    return status;
  }
  *out = session;
  return RZUI_OK;
}

int32_t rzui_open(const char *shell, const char *const *arguments, size_t count,
                  rzui_session **out) {
  if (!out)
    return RZUI_INVALID;
  *out = NULL;
  uint8_t request[header_bytes + max_open_bytes];
  size_t size = launch(request + header_bytes, shell, arguments, count);
  if (!size)
    return RZUI_INVALID;
  return connect_client(request, size, record_open, out);
}

int32_t rzui_open_panel(uint32_t edge, uint32_t cells, rzui_session **out) {
  if (!out)
    return RZUI_INVALID;
  *out = NULL;
  if ((edge != RZUI_RIGHT && edge != RZUI_BOTTOM) || !cells || cells > 255)
    return RZUI_INVALID;
  uint8_t request[header_bytes + 4];
  put16(request + header_bytes, edge);
  put16(request + header_bytes + 2, cells);
  return connect_client(request, 4, record_open_panel, out);
}

uint32_t rzui_panel_flags(const rzui_session *session) {
  return session ? session->panel_flags : 0;
}

int32_t rzui_open_default(rzui_session **out) {
  return rzui_open(NULL, NULL, 0, out);
}

static void clear_pending(rzui_session *session) {
  session->frame_bytes = 0;
  session->sent = 0;
  session->granted = false;
  session->pending = 0;
}

static int32_t disconnect(rzui_session *session, int32_t status) {
  if (session->reader >= 0) {
    close(session->reader);
    close(session->writer);
    session->reader = -1;
    session->writer = -1;
  }
  clear_pending(session);
  free(session->frame);
  session->frame = NULL;
  session->frame_capacity = 0;
  return status;
}

void rzui_close(rzui_session *session) {
  if (session) {
    disconnect(session, RZUI_CLOSED);
    free(session);
  }
}

static int32_t read_to(rzui_session *session, size_t end) {
  while (session->received < end) {
    ssize_t count = read(session->reader, session->incoming + session->received,
                         end - session->received);
    if (count > 0)
      session->received += (size_t)count;
    else if (count == 0)
      return session->received ? RZUI_PROTOCOL_ERROR : RZUI_CLOSED;
    else if (errno != EINTR)
      return would_block() ? RZUI_AGAIN : RZUI_IO_ERROR;
  }
  return RZUI_OK;
}

static int32_t decode(rzui_session *session, uint32_t kind, const uint8_t *body,
                      uint32_t size, rzui_event *event) {
  switch (kind) {
  case record_viewport:
  case record_panel_viewport: {
    if ((kind == record_panel_viewport) != session->panel ||
        size != (session->panel ? 20u : 16u))
      break;
    rzui_viewport view = {word(body), word(body + 4), word(body + 8),
                          word(body + 12)};
    if (!view.generation || view.generation < session->viewport.generation ||
        !view.columns || view.columns > UINT16_MAX || !view.rows ||
        view.rows > UINT16_MAX || view.max_frame_bytes < frame_header_bytes ||
        view.max_frame_bytes > max_frame_bytes)
      break;
    session->panel_flags = session->panel ? word(body + 16) : 0;
    if ((session->panel_flags & RZUI_PANEL_HIDDEN) &&
        (view.columns != 1 || view.rows != 1))
      break;
    session->viewport = view;
    event->kind = RZUI_VIEWPORT;
    event->viewport = view;
    return RZUI_OK;
  }
  case record_grant:
    if (size != 4 || !session->pending || word(body) != session->pending ||
        session->granted)
      break;
    session->granted = true;
    return handled_grant;
  case record_result: {
    if (size != 8 || !session->pending || word(body) != session->pending)
      break;
    uint32_t result = word(body + 4);
    if (result > 1 ||
        (session->granted && session->sent != session->frame_bytes) ||
        (result == 0 && !session->granted))
      break;
    event->kind = RZUI_FRAME_RESULT;
    event->frame_id = session->pending;
    event->accepted = result == 0;
    clear_pending(session);
    return RZUI_OK;
  }
  case record_input:
    if (size < input_header_bytes)
      break;
    event->kind = RZUI_INPUT;
    event->frame_id = word(body);
    event->input.kind = word(body + 4);
    event->input.key_code = word(body + 8);
    event->input.modifiers = word(body + 12);
    event->input.column = word(body + 16);
    event->input.row = word(body + 20);
    event->input.text_bytes = size - input_header_bytes;
    memcpy(event->input.text, body + input_header_bytes,
           event->input.text_bytes);
    return RZUI_OK;
  case record_closed:
    if (size == 0)
      return RZUI_CLOSED;
    break;
  }
  return RZUI_PROTOCOL_ERROR;
}

static int32_t next_record(rzui_session *session, rzui_event *event) {
  int32_t status = read_to(session, header_bytes);
  if (status != RZUI_OK)
    return status;
  const uint8_t *data = session->incoming;
  uint32_t type = word(data + 4);
  uint32_t size = word(data + 8);
  if (memcmp(data, "RZUI", 4) || (type & 0xffff) != 1 || size > max_event_bytes)
    return RZUI_PROTOCOL_ERROR;
  status = read_to(session, header_bytes + size);
  if (status != RZUI_OK)
    return status;
  session->received = 0;
  return decode(session, type >> 16, data + header_bytes, size, event);
}

static bool sending(const rzui_session *session) {
  return session->granted && session->sent < session->frame_bytes;
}

int32_t rzui_read_descriptor(const rzui_session *session) {
  return session ? session->reader : -1;
}

int32_t rzui_next(rzui_session *session, int32_t timeout_ms,
                  rzui_event *event) {
  if (!session || !event || timeout_ms < 0)
    return RZUI_INVALID;
  if (session->reader < 0)
    return RZUI_CLOSED;
  memset(event, 0, sizeof(*event));
  int64_t deadline = monotonic_ms() + timeout_ms;
  for (;;) {
    if (sending(session)) {
      ssize_t count =
          write_packet(session->writer, session->frame + session->sent,
                       session->frame_bytes - session->sent);
      if (count > 0)
        session->sent += (size_t)count;
      else if (count < 0 && !would_block())
        return disconnect(session, write_status());
      else if (count == 0)
        return disconnect(session, RZUI_IO_ERROR);
    }
    int32_t status = next_record(session, event);
    if (status == handled_grant)
      continue;
    if (status == RZUI_OK)
      return status;
    if (status != RZUI_AGAIN)
      return disconnect(session, status);

    struct pollfd fds[] = {{.fd = session->reader, .events = POLLIN},
                           {.fd = session->writer, .events = POLLOUT}};
    status = wait_for(fds, sending(session) ? 2 : 1, deadline);
    if (status != RZUI_OK)
      return status == RZUI_AGAIN ? status : disconnect(session, status);
  }
}

static bool shell_fits(const rzui_rect *rect, rzui_viewport view) {
  if (!rect->columns || !rect->rows)
    return !rect->column && !rect->row && !rect->columns && !rect->rows;
  return rect->column <= view.columns && rect->row <= view.rows &&
         rect->columns <= view.columns - rect->column &&
         rect->rows <= view.rows - rect->row;
}

static size_t frame_size(rzui_viewport view, const rzui_rect *shell,
                         const rzui_run *runs, size_t count) {
  size_t size = frame_header_bytes;
  uint32_t previous_row = 0, previous_end = 0;
  if (!shell_fits(shell, view) || count > UINT16_MAX ||
      count > (size_t)view.columns * view.rows || (count && !runs))
    return 0;
  for (size_t i = 0; i < count; ++i) {
    const rzui_run *run = &runs[i];
    if (run->row >= view.rows || run->column >= view.columns || !run->columns ||
        run->columns > view.columns - run->column || run->row < previous_row ||
        (run->row == previous_row && run->column < previous_end) ||
        run->foreground > 0xffffff || run->background > 0xffffff ||
        run->attributes > 0xf || run->text_bytes > UINT16_MAX ||
        (run->text_bytes && !run->text))
      return 0;
    if (shell->columns && run->row >= shell->row &&
        run->row < shell->row + shell->rows &&
        run->column < shell->column + shell->columns &&
        run->column + run->columns > shell->column)
      return 0;
    size += run_header_bytes + run->text_bytes;
    if (size > view.max_frame_bytes)
      return 0;
    previous_row = run->row;
    previous_end = run->column + run->columns;
  }
  return size;
}

static void encode_frame(uint8_t *data, uint32_t generation, uint32_t id,
                         const rzui_rect *shell, const rzui_run *runs,
                         size_t count) {
  put32(data, generation);
  put32(data + 4, id);
  put16(data + 8, shell->column);
  put16(data + 10, shell->row);
  put16(data + 12, shell->columns);
  put16(data + 14, shell->rows);
  put16(data + 16, (uint32_t)count);
  data += frame_header_bytes;
  for (size_t i = 0; i < count; ++i) {
    const rzui_run *run = &runs[i];
    put16(data, run->row);
    put16(data + 2, run->column);
    put16(data + 4, run->columns);
    put32(data + 6, run->foreground);
    put32(data + 10, run->background);
    data[14] = (uint8_t)run->attributes;
    put16(data + 15, (uint32_t)run->text_bytes);
    data += run_header_bytes;
    if (run->text_bytes) {
      memcpy(data, run->text, run->text_bytes);
      data += run->text_bytes;
    }
  }
}

static int32_t can_submit(rzui_session *session, uint32_t generation,
                          uint32_t *frame_id) {
  if (!session || !frame_id || session->last_frame == UINT32_MAX)
    return RZUI_INVALID;
  if (session->writer < 0)
    return RZUI_CLOSED;
  if (session->pending)
    return RZUI_PENDING;
  if (!generation || generation != session->viewport.generation ||
      (session->panel_flags & RZUI_PANEL_HIDDEN))
    return RZUI_STALE_VIEWPORT;
  return RZUI_OK;
}

/* One in-flight frame per connection. Grow its storage only when needed. */
static uint8_t *reserve_frame(rzui_session *session, uint32_t kind,
                              size_t size) {
  size_t needed = header_bytes + size;
  if (needed > session->frame_capacity) {
    uint8_t *larger = realloc(session->frame, needed);
    if (!larger)
      return NULL;
    session->frame = larger;
    session->frame_capacity = needed;
  }
  header(session->frame, kind, (uint32_t)size);
  return session->frame + header_bytes;
}

static int32_t offer_frame(rzui_session *session, uint32_t generation,
                           uint32_t id, size_t size, uint32_t *frame_id) {
  uint8_t offer[header_bytes + 12];
  header(offer, record_offer, 12);
  put32(offer + header_bytes, generation);
  put32(offer + header_bytes + 4, id);
  put32(offer + header_bytes + 8, (uint32_t)size);
  ssize_t written = write_packet(session->writer, offer, sizeof(offer));
  if (written != (ssize_t)sizeof(offer)) {
    int32_t status = written < 0 && would_block() ? RZUI_AGAIN
                     : written < 0                ? write_status()
                                                  : RZUI_IO_ERROR;
    return status == RZUI_AGAIN ? status : disconnect(session, status);
  }
  session->frame_bytes = header_bytes + size;
  session->pending = id;
  session->last_frame = id;
  *frame_id = id;
  return RZUI_OK;
}

int32_t rzui_submit(rzui_session *session, uint32_t generation,
                    const rzui_rect *shell, const rzui_run *runs, size_t count,
                    uint32_t *frame_id) {
  int32_t status = can_submit(session, generation, frame_id);
  if (status != RZUI_OK)
    return status;
  const rzui_rect empty = {0};
  if (!shell)
    shell = &empty;
  if (session->panel &&
      (shell->column || shell->row || shell->columns || shell->rows))
    return RZUI_INVALID;
  size_t size = frame_size(session->viewport, shell, runs, count);
  if (!size)
    return RZUI_INVALID;
  uint8_t *body = reserve_frame(session, record_frame, size);
  if (!body)
    return RZUI_NO_MEMORY;
  uint32_t id = session->last_frame + 1;
  encode_frame(body, generation, id, shell, runs, count);
  return offer_frame(session, generation, id, size, frame_id);
}

static int32_t send_image(rzui_session *session, uint32_t generation,
                          uint32_t width, uint32_t height, const uint8_t *rgba,
                          size_t bytes, const rzui_frame_builder *overlay,
                          uint32_t *frame_id) {
  int32_t status = can_submit(session, generation, frame_id);
  if (status != RZUI_OK)
    return status;
  if (!(session->panel_flags & RZUI_PANEL_PIXELS) || !rgba || !width ||
      !height || width > 8192 || height > 8192 ||
      bytes != (size_t)width * height * 4 ||
      bytes > session->viewport.max_frame_bytes - 16)
    return RZUI_INVALID;
  const rzui_rect empty = {0};
  size_t size = 16 + bytes;
  if (overlay) {
    if (!overlay->begun || !(session->panel_flags & RZUI_PANEL_LAYERS))
      return RZUI_INVALID;
    size_t cells = frame_size(session->viewport, &empty, overlay->runs,
                              overlay->run_count);
    if (!cells || cells > session->viewport.max_frame_bytes - size)
      return RZUI_INVALID;
    size += cells;
  }
  uint8_t *body =
      reserve_frame(session, overlay ? record_layers : record_pixels, size);
  if (!body)
    return RZUI_NO_MEMORY;
  uint32_t id = session->last_frame + 1;
  put32(body, generation);
  put32(body + 4, id);
  put32(body + 8, width);
  put32(body + 12, height);
  memcpy(body + 16, rgba, bytes);
  if (overlay)
    encode_frame(body + 16 + bytes, generation, id, &empty, overlay->runs,
                 overlay->run_count);
  return offer_frame(session, generation, id, size, frame_id);
}

int32_t rzui_submit_pixels(rzui_session *session, uint32_t generation,
                           uint32_t width, uint32_t height, const uint8_t *rgba,
                           size_t bytes, uint32_t *frame_id) {
  return send_image(session, generation, width, height, rgba, bytes, NULL,
                    frame_id);
}

int32_t rzui_frame_submit_layers(rzui_session *session, uint32_t generation,
                                 uint32_t width, uint32_t height,
                                 const uint8_t *rgba, size_t bytes,
                                 const rzui_frame_builder *builder,
                                 uint32_t *frame_id) {
  if (!builder)
    return RZUI_INVALID;
  return send_image(session, generation, width, height, rgba, bytes, builder,
                    frame_id);
}

rzui_frame_builder *rzui_frame_create(void) {
  return calloc(1, sizeof(rzui_frame_builder));
}

void rzui_frame_destroy(rzui_frame_builder *builder) {
  if (builder) {
    free(builder->runs);
    free(builder->text);
    free(builder);
  }
}

int32_t rzui_frame_begin(rzui_frame_builder *builder, size_t runs,
                         size_t text_bytes) {
  size_t available = max_frame_bytes - frame_header_bytes;
  if (!builder || text_bytes > available || runs > UINT16_MAX ||
      runs > (available - text_bytes) / run_header_bytes)
    return RZUI_INVALID;
  if (runs > builder->run_capacity) {
    rzui_run *buffer = realloc(builder->runs, runs * sizeof(*buffer));
    if (!buffer)
      return RZUI_NO_MEMORY;
    builder->runs = buffer;
    builder->run_capacity = runs;
  }
  if (text_bytes > builder->text_capacity) {
    char *buffer = realloc(builder->text, text_bytes);
    if (!buffer)
      return RZUI_NO_MEMORY;
    builder->text = buffer;
    builder->text_capacity = text_bytes;
  }
  builder->run_limit = runs;
  builder->text_limit = text_bytes;
  builder->run_count = 0;
  builder->text_used = 0;
  builder->begun = true;
  return RZUI_OK;
}

int32_t rzui_frame_add(rzui_frame_builder *builder, uint32_t row,
                       uint32_t column, uint32_t columns, uint32_t foreground,
                       uint32_t background, uint32_t attributes,
                       const uint8_t *text, size_t text_bytes) {
  if (!builder || !builder->begun || builder->run_count == builder->run_limit ||
      text_bytes > UINT16_MAX ||
      text_bytes > builder->text_limit - builder->text_used ||
      (text_bytes && !text))
    return RZUI_INVALID;
  rzui_run *run = &builder->runs[builder->run_count++];
  *run = (rzui_run){.row = row,
                    .column = column,
                    .columns = columns,
                    .foreground = foreground,
                    .background = background,
                    .attributes = attributes,
                    .text_bytes = text_bytes};
  if (text_bytes) {
    char *destination = builder->text + builder->text_used;
    memcpy(destination, text, text_bytes);
    run->text = destination;
    builder->text_used += text_bytes;
  }
  return RZUI_OK;
}

int32_t rzui_frame_submit(rzui_session *session, uint32_t generation,
                          const rzui_rect *shell,
                          const rzui_frame_builder *builder,
                          uint32_t *frame_id) {
  if (!builder || !builder->begun)
    return RZUI_INVALID;
  return rzui_submit(session, generation, shell, builder->runs,
                     builder->run_count, frame_id);
}
