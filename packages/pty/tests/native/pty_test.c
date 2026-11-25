/* Drive the production reactor with deterministic I/O, then audit a real
 * launch. */
#include "../../native/pty_spawn.c"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <termios.h>
#include <unistd.h>

enum { SHELL_PID = 5100, FOREGROUND = 5101, MEMBER = 5102 };

static struct {
  bool active, eof, exited, group_alive, leader_gone, fail_hangup;
  int wait_error, reap_error, read_calls, write_calls, kills;
  size_t read_remaining, written;
  uint8_t received[128];
} fake;

static pthread_mutex_t spawn_gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t spawn_changed = PTHREAD_COND_INITIALIZER;
static bool spawn_entered, spawn_released;

static ssize_t pty_read(int fd, void *bytes, size_t length) {
  if (!fake.active)
    return read(fd, bytes, length);
  ++fake.read_calls;
  if (fake.read_remaining) {
    size_t count = fake.read_remaining < length ? fake.read_remaining : length;
    memset(bytes, 0xa5, count);
    fake.read_remaining -= count;
    return (ssize_t)count;
  }
  if (fake.eof)
    return 0;
  errno = EAGAIN;
  return -1;
}

static ssize_t pty_write(int fd, const void *bytes, size_t length) {
  if (!fake.active)
    return write(fd, bytes, length);
  ++fake.write_calls;
  if (fake.write_calls == 1 || fake.write_calls == 3) {
    errno = fake.write_calls == 1 ? EINTR : EAGAIN;
    return -1;
  }
  size_t count = length < 2 ? length : 2;
  assert(fake.written + count <= sizeof(fake.received));
  memcpy(fake.received + fake.written, bytes, count);
  fake.written += count;
  return (ssize_t)count;
}

static int pty_waitid(idtype_t kind, id_t pid, siginfo_t *info, int flags) {
  if (!fake.active)
    return waitid(kind, pid, info, flags);
  assert(kind == P_PID && pid == SHELL_PID);
  assert(flags == (WNOHANG | WNOWAIT | WEXITED));
  if (fake.wait_error) {
    errno = fake.wait_error;
    fake.wait_error = 0;
    return -1;
  }
  if (fake.exited)
    info->si_pid = SHELL_PID;
  return 0;
}

static pid_t pty_waitpid(pid_t pid, int *status, int flags) {
  if (!fake.active)
    return waitpid(pid, status, flags);
  assert(pid == SHELL_PID && flags == WNOHANG);
  if (fake.reap_error) {
    errno = fake.reap_error;
    fake.reap_error = 0;
    return -1;
  }
  if (!fake.exited)
    return 0;
  *status = SIGKILL;
  return SHELL_PID;
}

static int pty_kill(pid_t target, int signal_number) {
  if (!fake.active)
    return kill(target, signal_number);
  assert(target == -SHELL_PID || target == -FOREGROUND);
  if (signal_number == SIGHUP && fake.fail_hangup) {
    errno = EPERM;
    return -1;
  }
  if (signal_number == SIGKILL) {
    ++fake.kills;
    if (target == -SHELL_PID)
      fake.exited = true;
    else
      fake.group_alive = false;
  }
  return 0;
}

static pid_t pty_foreground(int fd) {
  return fake.active ? (fake.group_alive ? FOREGROUND : SHELL_PID)
                     : tcgetpgrp(fd);
}

static pid_t pty_group(pid_t pid) {
  if (!fake.active)
    return getpgid(pid);
  if (fake.group_alive &&
      (pid == MEMBER || (pid == FOREGROUND && !fake.leader_gone)))
    return FOREGROUND;
  return pid == SHELL_PID ? pid : -1;
}

static pid_t pty_session(pid_t pid) {
  if (!fake.active)
    return getsid(pid);
  return pty_group(pid) > 0 ? SHELL_PID : -1;
}

static int pty_listpids(uint32_t type, uint32_t group, void *buffer,
                        int length) {
  if (!fake.active)
    return proc_listpids(type, group, buffer, length);
  assert(type == PROC_PGRP_ONLY && length >= (int)sizeof(pid_t));
  if (group != FOREGROUND || !fake.group_alive)
    return 0;
  *(pid_t *)buffer = MEMBER;
  return sizeof(pid_t);
}

static int fixture_fd(void) {
  int fd = open("/dev/null", O_RDWR | O_CLOEXEC);
  assert(fd >= 0);
  atomic_fetch_add(&rz_pty_descriptors, 1);
  return fd;
}

static struct RzPtyIssue pty_spawn(struct RzPtyLaunch *launch,
                                   const int wake[2],
                                   struct RzPtyChild *child) {
  if (!fake.active)
    return rz_pty_spawn(launch, wake, child);
  pthread_mutex_lock(&spawn_gate);
  spawn_entered = true;
  pthread_cond_signal(&spawn_changed);
  while (!spawn_released)
    pthread_cond_wait(&spawn_changed, &spawn_gate);
  pthread_mutex_unlock(&spawn_gate);
  *child = (struct RzPtyChild){SHELL_PID, fixture_fd(), -1};
  return (struct RzPtyIssue){0};
}

#define RINZU_PTY_FAKE_OS 1
#include "../../native/pty.c"

static void no_resources(void) {
  struct RzPtyResources counts;
  rinzu_pty_resources(&counts);
  assert(!counts.sessions && !counts.descriptors && !counts.children &&
         !counts.reactors && !counts.waits);
}

static struct Pty *fixture(void) {
  static const uint8_t spec[] = "/bin/zsh\0/\0-d\0-f\0-c\0printf tail; exit 23";
  struct Pty *s = rinzu_pty_create(spec, sizeof(spec), 4, 0, false, 24, 80);
  assert(s);
  return s;
}

static struct Pty *manually_started(void) {
  memset(&fake, 0, sizeof(fake));
  fake.active = true;
  struct Pty *s = fixture();
  s->scheduled = s->started = s->started_taken = true;
  s->child = (struct RzPtyChild){SHELL_PID, fixture_fd(), -1};
  atomic_fetch_add(&live_children, 1);
  return s;
}

static void wait_done(void *completion) {
  assert(completion);
  const struct timespec nap = {.tv_nsec = 1000000};
  int64_t limit = now_ms() + 5000;
  while (!rinzu_native_completion_is_done(completion)) {
    assert(now_ms() < limit);
    nanosleep(&nap, NULL);
  }
}

static struct RzPtyEvent take(struct Pty *s) {
  wait_done(rinzu_pty_begin_wait(s));
  struct RzPtyEvent event;
  assert(!rinzu_pty_take(s, &event));
  rinzu_pty_end_wait(s);
  return event;
}

static struct RzPtyResult dispose_manual(struct Pty *s) {
  finish_locked(s, false);
  s->scheduled = false; /* The fixture drove the reactor on this thread. */
  struct RzPtyResult result;
  assert(!rinzu_pty_destroy(s, &result));
  no_resources();
  return result;
}

static void writes(void) {
  struct Pty *s = manually_started();
  const uint8_t expected[] = {'a', 'b', 'c', 'd', 'e', 0,
                              255, 'p', 27,  'R', 'z'};
  const size_t lengths[] = {5, 2, 3, 1};
  size_t offset = 0;
  for (unsigned i = 0; i < RZ_PTY_SLOTS; ++i) {
    assert(rinzu_pty_submit(s, expected + offset, lengths[i]) == i + 1);
    offset += lengths[i];
  }
  assert(!rinzu_pty_submit(s, expected, 1));
  assert(rinzu_pty_submit(s, expected, 0) == -2);
  write_ready(s);
  assert(s->writes[0].offset == 0);
  write_ready(s);
  assert(s->writes[0].offset == 2 && !s->write_done);
  write_ready(s);
  assert(s->writes[0].offset == 2 && !s->write_done);
  for (unsigned i = 0; i < 10; ++i)
    write_ready(s);
  assert(!rinzu_pty_submit(s, expected,
                           1)); /* Unobserved receipts reserve credit. */
  assert(fake.written == sizeof(expected) &&
         !memcmp(fake.received, expected, sizeof(expected)));
  for (unsigned i = 0; i < RZ_PTY_SLOTS; ++i) {
    struct RzPtyEvent receipt = take(s);
    assert(receipt.kind == RZ_PTY_WRITE && receipt.sequence == i + 1 &&
           receipt.value == (int64_t)lengths[i] &&
           receipt.detail == receipt.value && !receipt.error);
  }
  assert(rinzu_pty_submit(s, expected, 5) == 5);
  write_ready(s);
  assert(!rinzu_pty_request_close(s, 0));
  assert(!advance_locked(s, 0));
  struct RzPtyEvent partial = take(s);
  assert(partial.kind == RZ_PTY_WRITE && partial.sequence == 5 &&
         partial.value == 5 && partial.detail == 2 &&
         partial.error == ECANCELED);
  fake.eof = true;
  append_output(s);
  fake.reap_error = EINTR;
  assert(!advance_locked(s, 1) && s->child.pid == SHELL_PID);
  assert(advance_locked(s, 1));
  assert(dispose_manual(s).kind == RZ_PTY_SIGNALED);
}

static void guarded_write_requires_its_foreground_group(void) {
  struct Pty *s = manually_started();
  const uint8_t data[] = {'o', 'k'};
  fake.group_alive = true;
  assert(rinzu_pty_submit_for_foreground(s, data, sizeof(data), FOREGROUND) ==
         1);
  fake.group_alive = false;
  write_ready(s);
  notify_locked(s);
  struct RzPtyEvent receipt = take(s);
  assert(receipt.kind == RZ_PTY_WRITE && receipt.sequence == 1 &&
         receipt.detail == 0 && receipt.error == ECANCELED);
  assert(fake.write_calls == 0);
  assert(!rinzu_pty_request_close(s, 0));
  assert(!advance_locked(s, 0));
  fake.eof = true;
  append_output(s);
  assert(advance_locked(s, 1));
  assert(dispose_manual(s).kind == RZ_PTY_SIGNALED);
}

static void reads_and_late_ack(void) {
  struct Pty *s = manually_started();
  int previous_fd = s->child.master;
  int64_t identity = rinzu_pty_identity(s);
  rinzu_native_completion_t *pending = rinzu_pty_begin_wait(s);
  assert(pending && !rinzu_native_completion_is_done(pending));
  atomic_store(&pending->cancelled, 1);
  assert(!advance_locked(s, 0) && rinzu_native_completion_is_done(pending));
  rinzu_pty_end_wait(s);
  fake.read_remaining = 100 * 1024 * 1024;
  fake.group_alive = fake.leader_gone = fake.fail_hangup = true;
  assert(!rinzu_pty_signal(
      s, 0)); /* The group can be signaled via its surviving member. */
  for (unsigned i = 0; i < RZ_PTY_SLOTS; ++i)
    append_output(s);
  assert(s->read_count == RZ_PTY_SLOTS);
  int calls = fake.read_calls;
  append_output(s);
  assert(fake.read_calls == calls);
  struct RzPtyEvent first = take(s);
  const rinzu_native_byte_array_t *span = rinzu_pty_read_bytes(s);
  assert(first.kind == RZ_PTY_OUTPUT && span->length == RZ_PTY_BYTES &&
         span->data[0] == 0xa5);
  assert(!rinzu_pty_begin_wait(s));
  assert(!rinzu_pty_ack(s, identity, first.sequence + 1));
  assert(rinzu_pty_ack(s, identity, first.sequence));
  assert(!rinzu_pty_ack(s, identity, first.sequence));
  append_output(s);
  assert(s->read_count == RZ_PTY_SLOTS);
  assert(!rinzu_pty_request_close(s, 75) && !rinzu_pty_request_close(s, 0));
  assert(!advance_locked(s, 0) && s->result.error == EPERM && !fake.kills);
  append_output(s);
  assert(s->result.truncated && !advance_locked(s, 74) && !fake.kills);
  struct RzPtyEvent buffered = take(s);
  assert(buffered.kind == RZ_PTY_OUTPUT &&
         rinzu_pty_ack(s, identity, buffered.sequence));
  append_output(s);
  assert(s->read_count == RZ_PTY_SLOTS - 1); /* No bytes after the first gap. */
  assert(!advance_locked(s, 75) && fake.kills == 2);
  assert(advance_locked(s, 75 + FINAL_DRAIN_MS));
  struct RzPtyResult report = dispose_manual(s);
  assert(report.kind == RZ_PTY_SIGNALED && report.status == SIGKILL &&
         report.stage == RZ_PTY_HANGUP && report.truncated);
  assert(fcntl(previous_fd, F_GETFD) == -1 && errno == EBADF);

  struct Pty *next = manually_started();
  assert(next->child.master == previous_fd);
  fake.read_remaining = 2;
  append_output(next);
  struct RzPtyEvent reused = take(next);
  assert(reused.sequence == first.sequence);
  assert(!rinzu_pty_ack(next, identity, reused.sequence));
  assert(rinzu_pty_ack(next, rinzu_pty_identity(next), reused.sequence));
  fake.wait_error = EINTR;
  assert(!advance_locked(next, 0) && next->child.pid == SHELL_PID);
  fake.wait_error = ECHILD;
  assert(!advance_locked(next, 0) && next->child.pid == -1);
  assert(rinzu_pty_signal(next, 0) == -ESRCH);
  assert(!rinzu_pty_request_close(next, 0));
  fake.eof = true;
  append_output(next);
  assert(advance_locked(next, 1) && !fake.kills);
  report = dispose_manual(next);
  assert(report.kind == RZ_PTY_CHILD_LOST && report.stage == RZ_PTY_WAIT &&
         report.error == ECHILD);
}

static void cancel_start(void) {
  memset(&fake, 0, sizeof(fake));
  fake.active = true;
  struct Pty *s = fixture();
  assert(!rinzu_pty_start(s) && !rinzu_pty_start(s));
  pthread_mutex_lock(&spawn_gate);
  while (!spawn_entered)
    pthread_cond_wait(&spawn_changed, &spawn_gate);
  pthread_mutex_unlock(&spawn_gate);
  void *ready = rinzu_pty_begin_wait(s);
  assert(ready && !rinzu_native_completion_is_done(ready));
  assert(!rinzu_pty_request_close(s, 0) && !rinzu_pty_request_close(s, 400));
  pthread_mutex_lock(&spawn_gate);
  spawn_released = true;
  pthread_cond_signal(&spawn_changed);
  pthread_mutex_unlock(&spawn_gate);
  wait_done(rinzu_pty_finished(s));
  struct RzPtyResult report;
  assert(rinzu_pty_destroy(s, &report) == -EBUSY);
  wait_done(ready);
  rinzu_pty_end_wait(s);
  assert(!rinzu_pty_destroy(s, &report) && report.kind == RZ_PTY_CANCELLED);
  no_resources();

  s = fixture();
  assert(!rinzu_pty_request_close(s, 0) && !rinzu_pty_start(s));
  wait_done(rinzu_pty_finished(s));
  assert(!rinzu_pty_destroy(s, &report) && report.kind == RZ_PTY_CANCELLED);
  no_resources();
}

static void kernel_resources(void) {
  fake.active = false;
  static const uint8_t spec[] =
      "/bin/zsh\0/\0-d\0-f\0-c\0/bin/stty -echo; printf ready; read command; "
      "printf tail; exit 23";
  struct Pty *s = rinzu_pty_create(spec, sizeof(spec), 4, 0, false, 24, 80);
  assert(s);
  assert(!rinzu_pty_start(s));
  struct RzPtyEvent started = take(s);
  assert(started.kind == RZ_PTY_STARTED && started.value > 1);
  pthread_mutex_lock(&s->lock);
  const int owned[] = {s->child.master, s->wake[0], s->wake[1]};
  assert(s->child.error_pipe == -1);
  pthread_mutex_unlock(&s->lock);
  for (unsigned i = 0; i < sizeof(owned) / sizeof(*owned); ++i) {
    int flags = fcntl(owned[i], F_GETFD);
    assert(flags >= 0 && (flags & FD_CLOEXEC));
  }

  char output[16] = {0};
  size_t length = 0;
  bool wrote = false, settled = false;
  for (;;) {
    struct RzPtyEvent event = take(s);
    if (event.kind == RZ_PTY_EOF) {
      assert(event.value == 1);
      break;
    }
    if (event.kind == RZ_PTY_WRITE) {
      assert(wrote && !settled && event.sequence == 1 && event.value == 3 &&
             event.detail == 3 && !event.error);
      settled = true;
      continue;
    }
    assert(event.kind == RZ_PTY_OUTPUT);
    const rinzu_native_byte_array_t *bytes = rinzu_pty_read_bytes(s);
    assert(length + bytes->length < sizeof(output));
    memcpy(output + length, bytes->data, bytes->length);
    length += bytes->length;
    assert(rinzu_pty_ack(s, rinzu_pty_identity(s), event.sequence));
    if (!wrote && length == 5) {
      assert(!strcmp(output, "ready"));
      assert(rinzu_pty_submit(s, (const uint8_t *)"go\n", 3) == 1);
      wrote = true;
    }
  }
  assert(wrote && settled && !strcmp(output, "readytail"));
  struct RzPtyEvent exit = take(s);
  assert(exit.kind == RZ_PTY_EXIT && exit.value == RZ_PTY_EXITED &&
         exit.detail == 23);
  wait_done(rinzu_pty_finished(s));
  struct RzPtyResult report;
  assert(!rinzu_pty_destroy(s, &report) && report.status == 23);
  int status;
  assert(waitpid((pid_t)started.value, &status, WNOHANG) == -1 &&
         errno == ECHILD);
  for (unsigned i = 0; i < sizeof(owned) / sizeof(*owned); ++i)
    assert(fcntl(owned[i], F_GETFD) == -1 && errno == EBADF);
  no_resources();
}

int rinzu_terminal_test_pty_reactor(void) {
  writes();
  guarded_write_requires_its_foreground_group();
  reads_and_late_ack();
  cancel_start();
  kernel_resources();
  puts("phase1 fake short-write/EINTR/EAGAIN/FIFO/ACK/FD-reuse/close=pass; "
       "native wait ownership=pass");
  return 0;
}
