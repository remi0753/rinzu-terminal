#ifndef RINZU_TERMINAL_PTY_H
#define RINZU_TERMINAL_PTY_H

#include <rinzu/native_bytes.h>
#include <stdbool.h>
#include <stdint.h>

enum {
  RZ_PTY_BYTES = 65536,
  RZ_PTY_SLOTS = 4,
  RZ_PTY_MAX_ARGS = 128,
  RZ_PTY_MAX_ENV = 128,
  RZ_PTY_MAX_GRACE_MS = 5000
};

enum RzPtyEventKind {
  RZ_PTY_STARTED = 1,
  RZ_PTY_OUTPUT,
  RZ_PTY_WRITE,
  RZ_PTY_EOF,
  RZ_PTY_FAULT,
  RZ_PTY_EXIT,
  RZ_PTY_END
};

enum RzPtyStage {
  RZ_PTY_OPEN = 1,
  RZ_PTY_FORK,
  RZ_PTY_SESSION,
  RZ_PTY_TERMINAL,
  RZ_PTY_STDIO,
  RZ_PTY_SIGNALS,
  RZ_PTY_CWD,
  RZ_PTY_EXEC,
  RZ_PTY_POLL,
  RZ_PTY_READ,
  RZ_PTY_WAIT,
  RZ_PTY_HANGUP
};

enum RzPtyExitKind {
  RZ_PTY_EXITED = 1,
  RZ_PTY_SIGNALED,
  RZ_PTY_CANCELLED,
  RZ_PTY_START_FAILED,
  RZ_PTY_CHILD_LOST
};

struct RzPtyEvent {
  int64_t kind, sequence, value, detail, error;
};

struct RzPtyResult {
  int64_t kind, status, stage, error, truncated;
};

struct RzPtySnapshot {
  int64_t child, foreground, echo, cwdError;
};

struct RzPtyResources {
  int64_t sessions, descriptors, children, reactors, waits;
};

/* Spec is executable, cwd, arguments (excluding argv[0]), then NAME=VALUE
   entries, each UTF-8 and NUL terminated. Configuration is copied on entry.
   All calls are by one Owner. Only request_close may accompany a pending
   receiver. Drain the wait before destroy. Negative statuses are -errno. */
void *rinzu_pty_create(const uint8_t *spec, size_t length, int64_t argc,
                       int64_t envc, bool login, int64_t rows, int64_t columns);
int64_t rinzu_pty_identity(void *session);
int32_t rinzu_pty_start(void *session);
/* Positive is a receipt ID, zero is full, -1 is closed, -2 is invalid length.
 */
int64_t rinzu_pty_submit(void *session, const uint8_t *bytes, size_t length);
/* Guard each write attempt with the owned foreground process group and ECHO. */
int64_t rinzu_pty_submit_for_foreground(void *session, const uint8_t *bytes,
                                        size_t length, int64_t foreground);
void *rinzu_pty_begin_wait(void *session);
int32_t rinzu_pty_take(void *session, struct RzPtyEvent *event);
void rinzu_pty_end_wait(void *session);
/* The returned span stays owned by the SDK through the exact ACK or destroy. */
const rinzu_native_byte_array_t *rinzu_pty_read_bytes(void *session);
bool rinzu_pty_ack(void *session, int64_t identity, int64_t sequence);

int32_t rinzu_pty_resize(void *session, int64_t rows, int64_t columns);
/* One means the child has stopped accepting updates. Negative is -errno. */
int32_t rinzu_pty_resize_viewport(void *session, int64_t rows, int64_t columns,
                                  int64_t width, int64_t height);
int32_t rinzu_pty_signal(void *session, int64_t kind);
int32_t rinzu_pty_snapshot(void *session, struct RzPtySnapshot *out);
const rinzu_native_byte_array_t *rinzu_pty_cwd_bytes(void *session);

int32_t rinzu_pty_request_close(void *session, int64_t grace_ms);
void *rinzu_pty_finished(void *session);
int32_t rinzu_pty_destroy(void *session, struct RzPtyResult *result);
void rinzu_pty_resources(struct RzPtyResources *out);

#endif
