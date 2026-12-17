#include "job.h"
#include <dispatch/dispatch.h>
#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <limits.h>
#include <mach/mach_time.h>
#include <poll.h>
#include <removefile.h>
#include <rinzu/native_completion.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <sys/event.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

// The VM always has its own process group and private pipes.
static volatile sig_atomic_t interrupted;
static int wake[2];
static volatile sig_atomic_t renderer;
static int sender = -1, receiver = -1;
static uint8_t packet[4 + 1114112];
static size_t received;
static rinzu_native_byte_array_t span;

static void interrupt_job(int signo) {
  int saved = errno;
  interrupted = signo;
  if (renderer > 0)
    kill(-renderer, SIGKILL);
  (void)write(wake[1], "x", 1);
  errno = saved;
}

int32_t rz_job_init(void) {
  if (pipe(wake) || fcntl(wake[1], F_SETFL, O_NONBLOCK) < 0)
    return -1;
  struct sigaction handler = {.sa_handler = interrupt_job};
  sigemptyset(&handler.sa_mask);
  if (sigaction(SIGHUP, &handler, NULL) || sigaction(SIGINT, &handler, NULL) ||
      sigaction(SIGTERM, &handler, NULL))
    return -1;
  return setenv("RINZU_EVIDENCE_OUTPUT", "/dev/null", 0);
}

int64_t rz_job_time(void) {
  return clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
}

int32_t rz_job_remove(const char *directory) {
  return removefile(directory, NULL, REMOVEFILE_RECURSIVE);
}

int32_t rz_job_run(const uint8_t *arguments, size_t length, const char *cwd,
                   const char *diagnostics) {
  if (!length || arguments[length - 1] || length > 65536 || interrupted)
    return -1;
  char *argv[48];
  size_t argc = 0;
  for (size_t i = 0; i < length; i += strlen(argv[argc - 1]) + 1) {
    if (argc == 47)
      return -1;
    argv[argc++] = (char *)arguments + i;
  }
  argv[argc] = NULL;
  posix_spawn_file_actions_t actions;
  posix_spawnattr_t attr;
  if (posix_spawn_file_actions_init(&actions))
    return -1;
  if (posix_spawnattr_init(&attr)) {
    posix_spawn_file_actions_destroy(&actions);
    return -1;
  }
  int error = posix_spawnattr_setflags(&attr, POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETPGROUP);
  if (!error)
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    error = posix_spawn_file_actions_addchdir_np(&actions, cwd);
#pragma clang diagnostic pop
  int input[2] = {-1, -1}, output[2] = {-1, -1};
  if (!error) {
    if (pipe(input) || pipe(output) || fcntl(input[1], F_SETNOSIGPIPE, 1) < 0 ||
        fcntl(input[1], F_SETFL, O_NONBLOCK) < 0 || fcntl(output[0], F_SETFL, O_NONBLOCK) < 0)
      error = errno;
  }
  if (!error)
    error = posix_spawn_file_actions_adddup2(&actions, input[0], STDIN_FILENO);
  if (!error)
    error = posix_spawn_file_actions_adddup2(&actions, output[1], STDOUT_FILENO);
  if (!error)
    error = posix_spawn_file_actions_addopen(&actions, STDERR_FILENO, diagnostics,
                                             O_WRONLY | O_CREAT | O_TRUNC, 0600);
  pid_t child;
  char *const environment[] = {NULL};
  if (!error)
    error = posix_spawn(&child, argv[0], &actions, &attr, argv, environment);
  posix_spawnattr_destroy(&attr);
  posix_spawn_file_actions_destroy(&actions);
  if (input[0] >= 0)
    close(input[0]);
  if (output[1] >= 0)
    close(output[1]);
  if (!error) {
    sender = input[1];
    receiver = output[0];
    received = 0;
    renderer = child;
    if (interrupted)
      kill(-child, SIGKILL);
  } else {
    if (input[1] >= 0)
      close(input[1]);
    if (output[0] >= 0)
      close(output[0]);
  }
  if (error)
    return -1;
  return child;
}

// The command serializes launches. Wait outside the Rinzu owner and wake it
// once on exit, a signal or a worker deadline.
static struct {
  rinzu_native_completion_v2_t completion;
  pid_t pid;
  int64_t timeout;
  int status;
} pending;

static int reap(pid_t child, int64_t ms) {
  if (child <= 0)
    return interrupted ? 128 + interrupted : -1;
  int64_t deadline = rz_job_time() + ms * 1000000;
  int queue = kqueue();
  struct kevent watch[2], result;
  EV_SET(&watch[0], child, EVFILT_PROC, EV_ADD | EV_ONESHOT, NOTE_EXIT, 0, NULL);
  EV_SET(&watch[1], wake[0], EVFILT_READ, EV_ADD | EV_ONESHOT, 0, 0, NULL);
  struct timespec limit = {.tv_sec = ms / 1000, .tv_nsec = (ms % 1000) * 1000000};
  int n = kevent(queue, watch, 2, &result, 1, ms ? &limit : NULL);
  if (queue >= 0)
    close(queue);
  int status;
  pid_t collected = waitpid(child, &status, WNOHANG);
  // A worker or agent can exit while EVFILT_PROC is being installed.
  // The process may already be gone from kqueue but not yet waitable.
  // The agent has no deadline (ms == 0). Keep waiting for its real status
  // while still allowing the wrapper's signal pipe to cancel the wait.
  if (n < 0 || (n > 0 && (result.flags & EV_ERROR))) {
    struct pollfd cancel = {wake[0], POLLIN, 0};
    while ((collected == 0 || (collected < 0 && errno == EINTR)) && !interrupted &&
           (!ms || rz_job_time() < deadline)) {
      poll(&cancel, 1, ms ? 1 : 10);
      collected = waitpid(child, &status, WNOHANG);
    }
  }
  if (collected < 0 && errno == ECHILD)
    return -1;
  if (collected != child) {
    bool failed = n <= 0 || (result.flags & EV_ERROR) || interrupted;
    if (failed)
      kill(ms ? -child : child, SIGKILL);
    pid_t done;
    do {
      done = waitpid(child, &status, 0);
    } while (done < 0 && errno == EINTR);
    if (failed || done != child)
      return interrupted ? 128 + interrupted : n == 0 ? 124 : -1;
  }
  return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
}

static void wait_for_job(void *unused) {
  (void)unused;
  pending.status = reap(pending.pid, pending.timeout);
  rinzu_native_completion_v2_publish(&pending.completion);
}

void *rz_job_wait(int32_t child, int64_t timeout_ms) {
  rinzu_native_completion_v2_init(&pending.completion);
  pending.pid = child;
  pending.timeout = timeout_ms;
  dispatch_async_f(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), NULL, wait_for_job);
  return &pending.completion;
}

int32_t rz_job_status(void) {
  return pending.status;
}
int32_t rz_job_interrupted(void) {
  return interrupted;
}

// The script reader exclusively owns stdin until EOF. Wait for either
// descriptor before starting a Rinzu read, without changing the PTY flags.
static void wait_for_input(void *unused) {
  (void)unused;
  struct pollfd fds[] = {{STDIN_FILENO, POLLIN, 0}, {wake[0], POLLIN, 0}};
  int n;
  do {
    n = poll(fds, 2, (int)pending.timeout);
  } while (n < 0 && errno == EINTR && !interrupted);
  pending.status = n == 0 ? 124 : (n > 0 && (fds[0].revents & (POLLIN | POLLHUP)) ? 0 : -1);
  rinzu_native_completion_v2_publish(&pending.completion);
}

void *rz_job_wait_input(int64_t timeout_ms) {
  rinzu_native_completion_v2_init(&pending.completion);
  pending.timeout = timeout_ms;
  dispatch_async_f(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), NULL, wait_for_input);
  return &pending.completion;
}

// File descriptors never escape the manager. Either pipe can be short, or
// close midway through a message. Each call consumes at most one packet.
int32_t rz_channel_fd(void) {
  return receiver;
}
void rz_channel_close(void) {
  renderer = 0;
  if (sender >= 0)
    close(sender);
  if (receiver >= 0)
    close(receiver);
  sender = receiver = -1;
  received = 0;
}
int32_t rz_channel_write(const uint8_t *data, size_t length) {
  if (length > 98308 || !length || sender < 0)
    return -1;
  int64_t deadline = rz_job_time() + 100000000;
  while (length) {
    ssize_t n = write(sender, data, length);
    if (n > 0) {
      data += n;
      length -= n;
      continue;
    }
    if (n < 0 && errno == EINTR)
      continue;
    if (n >= 0 || errno != EAGAIN)
      return -1;
    struct pollfd ready = {sender, POLLOUT, 0};
    int ms = (int)((deadline - rz_job_time()) / 1000000);
    if (ms <= 0 || poll(&ready, 1, ms) <= 0)
      return -1;
  }
  return 0;
}
bool rz_job_usage(struct RzJobUsage *out) {
  struct proc_taskinfo task;
  mach_timebase_info_data_t scale;
  if (renderer <= 0 ||
      proc_pidinfo(renderer, PROC_PIDTASKINFO, 0, &task, sizeof(task)) != sizeof(task) ||
      mach_timebase_info(&scale) != KERN_SUCCESS || !scale.denom)
    return false;
  // PROC_PIDTASKINFO reports Mach ticks, including all live threads.
  // Convert the sum just once, without rounding the two counters separately.
  __uint128_t ticks = (__uint128_t)task.pti_total_user + task.pti_total_system;
  out->residentBytes = (int64_t)task.pti_resident_size;
  out->cpuNs = (int64_t)(ticks * scale.numer / scale.denom);
  return true;
}
int32_t rz_channel_read(void) {
  if (interrupted || receiver < 0)
    return -1;
  for (;;) {
    size_t need = 4;
    if (received >= 4) {
      uint32_t size;
      memcpy(&size, packet, 4);
      if (size < 4 || size > sizeof(packet) - 4)
        return -1;
      need += size;
      if (received == need) {
        span = (rinzu_native_byte_array_t){packet + 4, size};
        received = 0;
        return 1;
      }
    }
    ssize_t n = read(receiver, packet + received, need - received);
    if (n < 0 && errno == EAGAIN)
      return received ? 2 : 0;
    if (n < 0 && errno == EINTR)
      continue;
    if (n <= 0)
      return -1;
    received += n;
  }
}
const rinzu_native_byte_array_t *rz_channel_bytes(void) {
  return &span;
}

const rinzu_native_byte_array_t *rz_job_executable(void) {
  static _Thread_local char path[PROC_PIDPATHINFO_MAXSIZE];
  static _Thread_local rinzu_native_byte_array_t result;
  int n = proc_pidpath(getpid(), path, sizeof(path));
  result = (rinzu_native_byte_array_t){(uint8_t *)path, n > 0 ? strlen(path) : 0};
  return &result;
}

const rinzu_native_byte_array_t *rz_job_path(const char *path) {
  static _Thread_local char resolved[PATH_MAX];
  static _Thread_local rinzu_native_byte_array_t result;
  result = (rinzu_native_byte_array_t){(uint8_t *)resolved,
                                       realpath(path, resolved) ? strlen(resolved) : 0};
  return &result;
}
