#include "pty_spawn.h"

#include <errno.h>
#include <libproc.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <rinzu/native_completion.h>
#include <signal.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <sys/proc_info.h>
#include <sys/wait.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

/* The native fixture overrides the OS results and drives the same reactor
   steps. Production always uses the Darwin operations. */
#ifndef RINZU_PTY_FAKE_OS
#define pty_read read
#define pty_write write
#define pty_waitid waitid
#define pty_waitpid waitpid
#define pty_kill kill
#define pty_foreground tcgetpgrp
#define pty_session getsid
#define pty_group getpgid
#define pty_listpids proc_listpids
#define pty_spawn rz_pty_spawn
#endif

enum { TICK_MS = 20, EXEC_MS = 5000, FINAL_DRAIN_MS = 150, READ_BATCHES = 8 };

struct ReadSlot {
  int64_t id;
  rinzu_native_byte_array_t bytes;
  uint8_t data[RZ_PTY_BYTES];
};

struct WriteSlot {
  int64_t id;
  size_t length, offset;
  int error;
  pid_t foreground;
  uint8_t data[RZ_PTY_BYTES];
};

struct Pty {
  pthread_mutex_t lock;
  pthread_t reactor;
  struct RzPtyLaunch launch;
  struct RzPtyChild child;
  int wake[2];
  int64_t identity, next_read, next_write;
  pid_t launch_pid;

  bool scheduled, started, started_taken, finished;
  bool child_exited, closing, hangup_sent, kill_sent, start_cancelled;
  int64_t exec_deadline, grace, kill_at, drain_until;
  pid_t closing_group;
  struct RzPtyResult result;
  bool eof, natural_eof, eof_taken, fault_taken, exit_taken;

  rinzu_native_completion_v2_t ready, done;
  bool wait_armed;
  struct ReadSlot reads[RZ_PTY_SLOTS];
  unsigned read_head, read_count;
  bool read_delivered, prefer_read;
  uint8_t discard[4096];
  struct WriteSlot writes[RZ_PTY_SLOTS];
  unsigned write_head, write_count, write_done;

  rinzu_native_byte_array_t cwd_span;
  uint8_t cwd[PROC_PIDPATHINFO_MAXSIZE];
};

static _Atomic int64_t next_identity = 1;
static _Atomic int64_t live_sessions, live_children, live_reactors, live_waits;

static char *take_field(char **cursor, const char *end) {
  char *begin = *cursor;
  char *separator = memchr(begin, 0, (size_t)(end - begin));
  if (!separator)
    return NULL;
  *cursor = separator + 1;
  return begin;
}

static bool prepare_launch(struct RzPtyLaunch *launch, const uint8_t *bytes,
                           size_t length, int64_t argc, int64_t envc,
                           bool login, int64_t rows, int64_t columns) {
  if (!bytes || !length || length > RZ_PTY_BYTES || argc < 0 ||
      argc > RZ_PTY_MAX_ARGS || envc < 0 || envc > RZ_PTY_MAX_ENV || rows < 1 ||
      rows > USHRT_MAX || columns < 1 || columns > USHRT_MAX)
    return false;
  launch->storage = malloc(length);
  if (!launch->storage)
    return false;
  memcpy(launch->storage, bytes, length);
  char *cursor = launch->storage;
  const char *end = cursor + length;
  launch->executable = take_field(&cursor, end);
  launch->cwd = take_field(&cursor, end);
  if (!launch->executable || launch->executable[0] != '/' || !launch->cwd ||
      launch->cwd[0] != '/')
    return false;
  const char *basename = strrchr(launch->executable, '/') + 1;
  size_t name_length = strlen(basename);
  if (!name_length || name_length + login >= sizeof(launch->argv0))
    return false;
  if (login)
    launch->argv0[0] = '-';
  memcpy(launch->argv0 + login, basename, name_length + 1);
  launch->argv[0] = launch->argv0;
  for (int64_t i = 0; i < argc; ++i) {
    launch->argv[i + 1] = take_field(&cursor, end);
    if (!launch->argv[i + 1])
      return false;
  }
  for (int64_t i = 0; i < envc; ++i) {
    char *entry = take_field(&cursor, end);
    char *equals = entry ? strchr(entry, '=') : NULL;
    if (!equals || equals == entry)
      return false;
    size_t key_length = (size_t)(equals - entry + 1);
    for (int64_t prior = 0; prior < i; ++prior) {
      if (!strncmp(launch->env[prior], entry, key_length))
        return false;
    }
    launch->env[i] = entry;
  }
  launch->rows = (unsigned short)rows;
  launch->columns = (unsigned short)columns;
  return cursor == end;
}

static int64_t now_ms(void) {
  struct timespec now;
  clock_gettime(CLOCK_MONOTONIC, &now);
  return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static void wake_locked(struct Pty *s) {
  if (s->wake[1] < 0)
    return;
  uint8_t byte = 0;
  /* A full nonblocking pipe already contains a pending wake. The reactor
     closes both ends under this same lock. */
  while (write(s->wake[1], &byte, 1) < 0 && errno == EINTR) {
  }
}

static bool event_ready(const struct Pty *s) {
  return (s->started && !s->started_taken) || s->write_done || s->read_count ||
         (s->eof && !s->eof_taken) || (s->result.stage && !s->fault_taken) ||
         s->finished;
}

static void notify_locked(struct Pty *s) {
  if (!s->wait_armed || rinzu_native_completion_is_done(&s->ready.base))
    return;
  if (event_ready(s) ||
      atomic_load_explicit(&s->ready.base.cancelled, memory_order_acquire))
    rinzu_native_completion_v2_publish(&s->ready);
}

static void fault_locked(struct Pty *s, int stage, int error) {
  if (!s->result.stage) {
    s->result.stage = stage;
    s->result.error = error;
  }
}

static void cancel_locked(struct Pty *s, int64_t grace) {
  if (s->closing || s->finished)
    return;
  s->closing = true;
  s->grace = grace;
  s->start_cancelled = !s->started && !s->result.stage;
}

static void terminate_on_fault(struct Pty *s, int stage, int error) {
  fault_locked(s, stage, error);
  cancel_locked(s, 0);
}

static void stop_reading(struct Pty *s, bool natural) {
  if (s->eof)
    return;
  s->eof = true;
  s->natural_eof = natural;
  if (!natural && s->started)
    s->result.truncated = true;
}

static void finish_writes(struct Pty *s, int error) {
  while (s->write_done < s->write_count) {
    struct WriteSlot *slot =
        &s->writes[(s->write_head + s->write_done) % RZ_PTY_SLOTS];
    slot->error = error;
    ++s->write_done;
  }
}

static void depart_child(struct Pty *s, int kind, int value) {
  s->child.pid = -1;
  atomic_fetch_sub(&live_children, 1);
  s->result.kind = kind;
  s->result.status = value;
}

static void child_lost(struct Pty *s) {
  depart_child(s, RZ_PTY_CHILD_LOST, 0);
  /* An external reaper revoked our PID ownership. No numeric PID or group
     from this session may be targeted after this point. */
  fault_locked(s, RZ_PTY_WAIT, ECHILD);
}

static void reap_child(struct Pty *s) {
  int status;
  pid_t reaped = pty_waitpid(s->child.pid, &status, WNOHANG);
  if (reaped == s->child.pid) {
    if (WIFEXITED(status))
      depart_child(s, RZ_PTY_EXITED, WEXITSTATUS(status));
    else if (WIFSIGNALED(status))
      depart_child(s, RZ_PTY_SIGNALED, WTERMSIG(status));
  } else if (reaped < 0) {
    if (errno == ECHILD)
      child_lost(s);
    else if (errno != EINTR)
      terminate_on_fault(s, RZ_PTY_WAIT, errno);
  }
}

static void observe_child(struct Pty *s) {
  if (s->child.pid <= 0)
    return;
  siginfo_t info = {0};
  if (!pty_waitid(P_PID, (id_t)s->child.pid, &info,
                  WEXITED | WNOWAIT | WNOHANG)) {
    s->child_exited |= info.si_pid == s->child.pid;
    return;
  }
  if (errno == ECHILD)
    child_lost(s);
  else if (errno != EINTR) {
    terminate_on_fault(s, RZ_PTY_WAIT, errno);
    reap_child(s);
  }
}

static bool owned_group(const struct Pty *s, pid_t group) {
  if (s->child.pid <= 1 || group <= 1)
    return false;
  if (pty_group(group) == group && pty_session(group) == s->child.pid)
    return true;
  /* A pipeline can outlive its process-group leader. Validate a surviving
     member instead of signaling an unverified numeric group. */
  pid_t members[64];
  int bytes =
      pty_listpids(PROC_PGRP_ONLY, (uint32_t)group, members, sizeof(members));
  if (bytes <= 0 || bytes > (int)sizeof(members))
    return false;
  for (unsigned i = 0; i < (unsigned)bytes / sizeof(*members); ++i) {
    pid_t member = members[i];
    if (member > 1 && pty_group(member) == group &&
        pty_session(member) == s->child.pid)
      return true;
  }
  return false;
}

static pid_t foreground_group(const struct Pty *s) {
  if (s->child.master < 0)
    return -1;
  pid_t group = pty_foreground(s->child.master);
  return owned_group(s, group) ? group : -1;
}

static void close_signal(struct Pty *s, pid_t target, int signal_number) {
  if (pty_kill(target, signal_number) < 0 && errno != ESRCH)
    fault_locked(s, RZ_PTY_HANGUP, errno);
}

static void signal_close_groups(struct Pty *s, int signal_number) {
  if (s->child.pid <= 1)
    return;
  pid_t active = foreground_group(s);
  if (active > 1 && active != s->child.pid) {
    close_signal(s, -active, signal_number);
    if (signal_number == SIGHUP)
      close_signal(s, -active, SIGCONT);
  }
  if (s->closing_group > 1 && s->closing_group != active &&
      s->closing_group != s->child.pid && owned_group(s, s->closing_group))
    close_signal(s, -s->closing_group, signal_number);
  if (owned_group(s, s->child.pid)) {
    close_signal(s, -s->child.pid, signal_number);
    if (signal_number == SIGHUP)
      close_signal(s, -s->child.pid, SIGCONT);
  } else if (!s->started && !s->child_exited) {
    /* A cancelled child may still be between fork and setsid. */
    close_signal(s, s->child.pid, signal_number);
  }
}

static void append_output(struct Pty *s) {
  /* Once shutdown drops a byte, keep the delivered stream a contiguous prefix.
   */
  bool discard = s->read_count == RZ_PTY_SLOTS || s->result.truncated;
  if (discard && !s->closing)
    return;
  struct ReadSlot *slot =
      &s->reads[(s->read_head + s->read_count) % RZ_PTY_SLOTS];
  uint8_t *buffer = discard ? s->discard : slot->data;
  size_t maximum = discard ? sizeof(s->discard) : sizeof(slot->data);
  size_t size = 0;
  for (unsigned i = 0; i < READ_BATCHES && size < maximum; ++i) {
    ssize_t got = pty_read(s->child.master, buffer + size, maximum - size);
    if (got > 0) {
      size += (size_t)got;
    } else if (!got || errno == EIO) {
      stop_reading(s, true);
      break;
    } else if (errno != EINTR) {
      if (errno != EAGAIN && errno != EWOULDBLOCK) {
        terminate_on_fault(s, RZ_PTY_READ, errno);
        stop_reading(s, false);
      }
      break;
    }
  }
  if (!size)
    return;
  if (discard) {
    s->result.truncated = true;
    return;
  }
  slot->id = ++s->next_read;
  slot->bytes = (rinzu_native_byte_array_t){slot->data, size};
  ++s->read_count;
}

static void write_ready(struct Pty *s) {
  if (s->write_done == s->write_count || s->closing || s->eof ||
      s->child_exited || s->child.pid <= 0)
    return;
  struct WriteSlot *slot =
      &s->writes[(s->write_head + s->write_done) % RZ_PTY_SLOTS];
  if (slot->foreground > 1) {
    struct termios settings;
    if (foreground_group(s) != slot->foreground ||
        tcgetattr(s->child.master, &settings) || !(settings.c_lflag & ECHO)) {
      slot->error = ECANCELED;
      ++s->write_done;
      return;
    }
  }
  size_t remaining = slot->length - slot->offset;
  ssize_t sent =
      pty_write(s->child.master, slot->data + slot->offset, remaining);
  if (sent > 0) {
    slot->offset += (size_t)sent;
    if (slot->offset == slot->length)
      ++s->write_done;
  } else if (!sent ||
             (errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK)) {
    slot->error = sent < 0 ? errno : EIO;
    ++s->write_done;
  }
}

static void read_exec_report(struct Pty *s) {
  struct RzPtyIssue issue;
  ssize_t count = read(s->child.error_pipe, &issue, sizeof(issue));
  if (count < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK))
    return;
  int error = count < 0 ? errno : EIO;
  rz_pty_close_fd(&s->child.error_pipe);
  if (!count) {
    s->started = true;
  } else if (count == sizeof(issue)) {
    terminate_on_fault(s, issue.stage, issue.error);
  } else {
    terminate_on_fault(s, RZ_PTY_EXEC, error);
  }
}

static bool advance_locked(struct Pty *s, int64_t now) {
  observe_child(s);
  if (s->child.error_pipe >= 0 && now >= s->exec_deadline)
    terminate_on_fault(s, RZ_PTY_EXEC, ETIMEDOUT);
  if (s->closing && !s->hangup_sent) {
    s->hangup_sent = true;
    s->kill_at = now + s->grace;
    s->closing_group = foreground_group(s);
    rz_pty_close_fd(&s->child.error_pipe);
    signal_close_groups(s, SIGHUP);
    finish_writes(s, ECANCELED);
    if (!s->started)
      stop_reading(s, false);
  }
  if (s->closing && !s->kill_sent && now >= s->kill_at) {
    s->kill_sent = true;
    s->drain_until = now + FINAL_DRAIN_MS;
    signal_close_groups(s, SIGKILL);
  }
  if (s->kill_sent && now >= s->drain_until && !s->eof) {
    stop_reading(s, false);
    rz_pty_close_fd(&s->child.master);
  }
  if (s->eof || s->child_exited || s->child.pid <= 0)
    finish_writes(s, EPIPE);

  /* Keep the waitable child as the PID anchor during drain. On explicit
     close the saved foreground group also gets the deadline to settle. */
  bool foreground_alive = s->closing && s->closing_group > 1 &&
                          s->closing_group != s->child.pid &&
                          owned_group(s, s->closing_group);
  if (s->child_exited && s->eof && (!foreground_alive || s->kill_sent) &&
      s->child.pid > 0)
    reap_child(s);
  notify_locked(s);
  return s->eof && s->child.pid <= 0;
}

static void finish_locked(struct Pty *s, bool reactor) {
  rz_pty_close_fd(&s->child.error_pipe);
  rz_pty_close_fd(&s->child.master);
  rz_pty_close_fd(&s->wake[0]);
  rz_pty_close_fd(&s->wake[1]);
  if (s->start_cancelled)
    s->result.kind = RZ_PTY_CANCELLED;
  else if (!s->started && s->result.stage)
    s->result.kind = RZ_PTY_START_FAILED;
  s->finished = true;
  if (reactor)
    atomic_fetch_sub(&live_reactors, 1);
  notify_locked(s);
  rinzu_native_completion_v2_publish(&s->done);
}

static void drain_wake(int fd) {
  uint8_t bytes[64];
  while (read(fd, bytes, sizeof(bytes)) > 0) {
  }
}

static void *run_reactor(void *opaque) {
  struct Pty *s = opaque;
  atomic_fetch_add(&live_reactors, 1);
  pthread_mutex_lock(&s->lock);
  if (s->closing) {
    stop_reading(s, false);
    finish_locked(s, true);
    pthread_mutex_unlock(&s->lock);
    return NULL;
  }
  pthread_mutex_unlock(&s->lock);

  struct RzPtyChild child;
  struct RzPtyIssue issue = pty_spawn(&s->launch, s->wake, &child);
  pthread_mutex_lock(&s->lock);
  if (issue.error) {
    fault_locked(s, issue.stage, issue.error);
    stop_reading(s, false);
  } else {
    s->child = child;
    s->launch_pid = child.pid;
    atomic_fetch_add(&live_children, 1);
    s->exec_deadline = now_ms() + EXEC_MS;
  }
  while (!advance_locked(s, now_ms())) {
    short master_events = 0;
    if (s->started && !s->eof) {
      if (s->read_count < RZ_PTY_SLOTS || s->closing)
        master_events |= POLLIN;
      if (!s->closing && !s->child_exited && s->write_done < s->write_count)
        master_events |= POLLOUT;
    }
    struct pollfd fds[] = {
        {s->wake[0], POLLIN, 0},
        {master_events ? s->child.master : -1, master_events, 0},
        {s->child.error_pipe, POLLIN, 0}};
    pthread_mutex_unlock(&s->lock);
    int ready = poll(fds, sizeof(fds) / sizeof(*fds), TICK_MS);
    int error = errno;
    pthread_mutex_lock(&s->lock);
    if (ready < 0 && error != EINTR) {
      terminate_on_fault(s, RZ_PTY_POLL, error);
      stop_reading(s, false);
    }
    if (ready <= 0)
      continue;
    if (fds[0].revents & POLLIN)
      drain_wake(s->wake[0]);
    if (s->child.error_pipe >= 0 && fds[2].revents && !s->closing)
      read_exec_report(s);
    if (fds[1].revents & (POLLIN | POLLHUP | POLLERR)) {
      if (!s->eof)
        append_output(s);
    }
    if (fds[1].revents & POLLOUT)
      write_ready(s);
    if (fds[1].revents & POLLHUP)
      finish_writes(s, EPIPE);
    if (fds[1].revents & POLLNVAL) {
      terminate_on_fault(s, RZ_PTY_POLL, EBADF);
      stop_reading(s, false);
    }
  }
  finish_locked(s, true);
  pthread_mutex_unlock(&s->lock);
  return NULL;
}

void *rinzu_pty_create(const uint8_t *spec, size_t length, int64_t argc,
                       int64_t envc, bool login, int64_t rows,
                       int64_t columns) {
  struct Pty *s = calloc(1, sizeof(*s));
  if (!s)
    return NULL;
  if (!prepare_launch(&s->launch, spec, length, argc, envc, login, rows,
                      columns) ||
      pthread_mutex_init(&s->lock, NULL)) {
    free(s->launch.storage);
    free(s);
    return NULL;
  }
  s->identity = atomic_fetch_add(&next_identity, 1);
  s->child = (struct RzPtyChild){.pid = -1, .master = -1, .error_pipe = -1};
  s->wake[0] = s->wake[1] = -1;
  rinzu_native_completion_v2_init(&s->done);
  atomic_fetch_add(&live_sessions, 1);
  return s;
}

int64_t rinzu_pty_identity(void *opaque) {
  return ((struct Pty *)opaque)->identity;
}

int32_t rinzu_pty_start(void *opaque) {
  struct Pty *s = opaque;
  pthread_mutex_lock(&s->lock);
  int error = 0;
  if (!s->scheduled && !s->finished) {
    error = rz_pty_wake_pipe(s->wake);
    if (!error)
      error = pthread_create(&s->reactor, NULL, run_reactor, s);
    if (error) {
      rz_pty_close_fd(&s->wake[0]);
      rz_pty_close_fd(&s->wake[1]);
    } else {
      s->scheduled = true;
    }
  }
  pthread_mutex_unlock(&s->lock);
  return -error;
}

static int64_t submit(struct Pty *s, const uint8_t *bytes, size_t length,
                      pid_t foreground) {
  if (!bytes || !length || length > RZ_PTY_BYTES)
    return -2;
  pthread_mutex_lock(&s->lock);
  int64_t id = -1;
  if (s->started && !s->closing && !s->eof && !s->child_exited &&
      s->child.pid > 0) {
    id = 0;
    if (s->write_count < RZ_PTY_SLOTS) {
      struct WriteSlot *slot =
          &s->writes[(s->write_head + s->write_count) % RZ_PTY_SLOTS];
      id = slot->id = ++s->next_write;
      slot->length = length;
      slot->offset = 0;
      slot->error = 0;
      slot->foreground = foreground;
      memcpy(slot->data, bytes, length);
      ++s->write_count;
      wake_locked(s);
    }
  }
  pthread_mutex_unlock(&s->lock);
  return id;
}

int64_t rinzu_pty_submit(void *opaque, const uint8_t *bytes, size_t length) {
  return submit(opaque, bytes, length, 0);
}

int64_t rinzu_pty_submit_for_foreground(void *opaque, const uint8_t *bytes,
                                        size_t length, int64_t foreground) {
  if (foreground <= 1 || foreground > INT_MAX)
    return -2;
  return submit(opaque, bytes, length, (pid_t)foreground);
}

void *rinzu_pty_begin_wait(void *opaque) {
  struct Pty *s = opaque;
  pthread_mutex_lock(&s->lock);
  void *result = NULL;
  if ((s->scheduled || s->finished) && !s->wait_armed && !s->read_delivered) {
    rinzu_native_completion_v2_init(&s->ready);
    s->wait_armed = true;
    atomic_fetch_add(&live_waits, 1);
    notify_locked(s);
    result = &s->ready.base;
  }
  pthread_mutex_unlock(&s->lock);
  return result;
}

void rinzu_pty_end_wait(void *opaque) {
  struct Pty *s = opaque;
  pthread_mutex_lock(&s->lock);
  if (s->wait_armed) {
    if (!rinzu_native_completion_is_done(&s->ready.base))
      rinzu_native_completion_v2_publish(&s->ready);
    s->wait_armed = false;
    atomic_fetch_sub(&live_waits, 1);
  }
  pthread_mutex_unlock(&s->lock);
}

int32_t rinzu_pty_take(void *opaque, struct RzPtyEvent *event) {
  struct Pty *s = opaque;
  *event = (struct RzPtyEvent){0};
  pthread_mutex_lock(&s->lock);
  if (!s->wait_armed || !rinzu_native_completion_is_done(&s->ready.base) ||
      s->read_delivered) {
    pthread_mutex_unlock(&s->lock);
    return -EBUSY;
  }
  if (s->started && !s->started_taken) {
    s->started_taken = true;
    event->kind = RZ_PTY_STARTED;
    /* The launch ID is captured separately from the waitable PID. */
    event->value = s->launch_pid;
  } else if (s->write_done && (!s->read_count || !s->prefer_read)) {
    struct WriteSlot *slot = &s->writes[s->write_head];
    *event = (struct RzPtyEvent){RZ_PTY_WRITE, slot->id, (int64_t)slot->length,
                                 (int64_t)slot->offset, slot->error};
    s->write_head = (s->write_head + 1) % RZ_PTY_SLOTS;
    --s->write_count;
    --s->write_done;
    s->prefer_read = true;
  } else if (s->read_count) {
    s->read_delivered = true;
    s->prefer_read = false;
    event->kind = RZ_PTY_OUTPUT;
    event->sequence = s->reads[s->read_head].id;
    event->value = (int64_t)s->reads[s->read_head].bytes.length;
    event->detail = s->read_count > 1;
  } else if (s->result.stage && !s->fault_taken) {
    s->fault_taken = true;
    event->kind = RZ_PTY_FAULT;
    event->value = s->result.stage;
    event->error = s->result.error;
  } else if (s->eof && !s->eof_taken) {
    s->eof_taken = true;
    event->kind = RZ_PTY_EOF;
    event->value = s->natural_eof;
  } else if (s->finished && !s->exit_taken) {
    s->exit_taken = true;
    *event = (struct RzPtyEvent){RZ_PTY_EXIT, s->result.truncated,
                                 s->result.kind, s->result.status, 0};
  } else if (s->finished) {
    event->kind = RZ_PTY_END;
  }
  pthread_mutex_unlock(&s->lock);
  return event->kind ? 0 : -ECANCELED;
}

const rinzu_native_byte_array_t *rinzu_pty_read_bytes(void *opaque) {
  struct Pty *s = opaque;
  return s->read_delivered ? &s->reads[s->read_head].bytes : NULL;
}

bool rinzu_pty_ack(void *opaque, int64_t identity, int64_t sequence) {
  struct Pty *s = opaque;
  pthread_mutex_lock(&s->lock);
  bool matches = s->identity == identity && s->read_delivered &&
                 s->reads[s->read_head].id == sequence;
  if (matches) {
    s->read_delivered = false;
    s->read_head = (s->read_head + 1) % RZ_PTY_SLOTS;
    --s->read_count;
    wake_locked(s);
  }
  pthread_mutex_unlock(&s->lock);
  return matches;
}

static bool live_terminal(const struct Pty *s) {
  return s->started && !s->closing && !s->child_exited && s->child.pid > 1 &&
         !s->eof && s->child.master >= 0;
}

int32_t rinzu_pty_resize_viewport(void *opaque, int64_t rows, int64_t columns,
                                  int64_t width, int64_t height) {
  struct Pty *s = opaque;
  if (rows < 1 || rows > USHRT_MAX || columns < 1 || columns > USHRT_MAX ||
      width < 0 || width > USHRT_MAX || height < 0 || height > USHRT_MAX)
    return -EINVAL;
  struct winsize size = {.ws_row = (unsigned short)rows,
                         .ws_col = (unsigned short)columns,
                         .ws_xpixel = (unsigned short)width,
                         .ws_ypixel = (unsigned short)height};
  pthread_mutex_lock(&s->lock);
  int status = !live_terminal(s)                           ? 1
               : ioctl(s->child.master, TIOCSWINSZ, &size) ? -errno
                                                           : 0;
  pthread_mutex_unlock(&s->lock);
  return status;
}

int32_t rinzu_pty_resize(void *opaque, int64_t rows, int64_t columns) {
  int32_t status = rinzu_pty_resize_viewport(opaque, rows, columns, 0, 0);
  return status == 1 ? -EPIPE : status;
}

int32_t rinzu_pty_signal(void *opaque, int64_t kind) {
  static const int numbers[] = {SIGINT,  SIGTSTP, SIGQUIT,
                                SIGCONT, SIGHUP,  SIGTERM};
  if (kind < 0 || kind >= (int64_t)(sizeof(numbers) / sizeof(*numbers)))
    return -EINVAL;
  struct Pty *s = opaque;
  pthread_mutex_lock(&s->lock);
  pid_t group = live_terminal(s) ? foreground_group(s) : -1;
  int error = group < 0 ? ESRCH : pty_kill(-group, numbers[kind]) ? errno : 0;
  pthread_mutex_unlock(&s->lock);
  return -error;
}

int32_t rinzu_pty_snapshot(void *opaque, struct RzPtySnapshot *out) {
  struct Pty *s = opaque;
  pthread_mutex_lock(&s->lock);
  if (!live_terminal(s)) {
    pthread_mutex_unlock(&s->lock);
    return -EPIPE;
  }
  struct termios settings;
  if (tcgetattr(s->child.master, &settings)) {
    int error = errno;
    pthread_mutex_unlock(&s->lock);
    return -error;
  }
  *out = (struct RzPtySnapshot){s->child.pid, foreground_group(s),
                                !!(settings.c_lflag & ECHO), 0};
  s->cwd_span = (rinzu_native_byte_array_t){s->cwd, 0};
  struct proc_vnodepathinfo info;
  errno = 0;
  int length =
      proc_pidinfo(s->child.pid, PROC_PIDVNODEPATHINFO, 0, &info, sizeof(info));
  if (length == sizeof(info) && pty_session(s->child.pid) == s->child.pid) {
    size_t path_length =
        strnlen(info.pvi_cdir.vip_path, sizeof(info.pvi_cdir.vip_path));
    if (path_length && path_length < sizeof(info.pvi_cdir.vip_path)) {
      memcpy(s->cwd, info.pvi_cdir.vip_path, path_length);
      s->cwd_span.length = path_length;
    } else {
      out->cwdError = EIO;
    }
  } else {
    out->cwdError = errno ? errno : ESRCH;
  }
  pthread_mutex_unlock(&s->lock);
  return 0;
}

const rinzu_native_byte_array_t *rinzu_pty_cwd_bytes(void *opaque) {
  return &((struct Pty *)opaque)->cwd_span;
}

int32_t rinzu_pty_request_close(void *opaque, int64_t grace_ms) {
  if (grace_ms < 0 || grace_ms > RZ_PTY_MAX_GRACE_MS)
    return -EINVAL;
  struct Pty *s = opaque;
  pthread_mutex_lock(&s->lock);
  cancel_locked(s, grace_ms);
  if (!s->finished && !s->scheduled) {
    stop_reading(s, false);
    finish_locked(s, false);
  }
  wake_locked(s);
  pthread_mutex_unlock(&s->lock);
  return 0;
}

void *rinzu_pty_finished(void *opaque) {
  return &((struct Pty *)opaque)->done.base;
}

int32_t rinzu_pty_destroy(void *opaque, struct RzPtyResult *result) {
  struct Pty *s = opaque;
  pthread_mutex_lock(&s->lock);
  if (!s->finished || s->wait_armed) {
    pthread_mutex_unlock(&s->lock);
    return -EBUSY;
  }
  *result = s->result;
  if (s->read_count)
    result->truncated = true;
  pthread_mutex_unlock(&s->lock);
  int error = s->scheduled ? pthread_join(s->reactor, NULL) : 0;
  if (error)
    return -error;
  pthread_mutex_destroy(&s->lock);
  free(s->launch.storage);
  free(s);
  atomic_fetch_sub(&live_sessions, 1);
  return 0;
}

void rinzu_pty_resources(struct RzPtyResources *out) {
  *out = (struct RzPtyResources){
      atomic_load(&live_sessions), atomic_load(&rz_pty_descriptors),
      atomic_load(&live_children), atomic_load(&live_reactors),
      atomic_load(&live_waits)};
}
