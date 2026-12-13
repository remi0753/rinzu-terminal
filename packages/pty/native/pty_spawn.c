#include "pty_spawn.h"

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <unistd.h>
#include <util.h>

/* Serialize the SDK's non-atomic Darwin openpty/pipe + CLOEXEC windows. */
static pthread_mutex_t spawn_lock = PTHREAD_MUTEX_INITIALIZER;
_Atomic int64_t rz_pty_descriptors;

void rz_pty_lock_descriptors(void) { pthread_mutex_lock(&spawn_lock); }

void rz_pty_unlock_descriptors(void) { pthread_mutex_unlock(&spawn_lock); }

void rz_pty_close_fd(int *fd) {
  if (*fd < 0)
    return;
  int owned = *fd;
  *fd = -1;
  close(
      owned); /* Darwin consumes the descriptor even if close is interrupted. */
  atomic_fetch_sub(&rz_pty_descriptors, 1);
}

static int prepare_fd(int *fd, bool nonblocking) {
  if (*fd <= STDERR_FILENO) {
    int moved = fcntl(*fd, F_DUPFD_CLOEXEC, STDERR_FILENO + 1);
    if (moved < 0)
      return errno;
    close(*fd);
    *fd = moved;
  }
  if (fcntl(*fd, F_SETFD, FD_CLOEXEC) < 0)
    return errno;
  if (nonblocking && fcntl(*fd, F_SETFL, O_NONBLOCK) < 0)
    return errno;
  return 0;
}

static int make_pipe(int ends[2], bool nonblocking_writer) {
  if (pipe(ends))
    return errno;
  atomic_fetch_add(&rz_pty_descriptors, 2);
  int error = prepare_fd(&ends[0], true);
  if (!error)
    error = prepare_fd(&ends[1], nonblocking_writer);
  if (error) {
    rz_pty_close_fd(&ends[0]);
    rz_pty_close_fd(&ends[1]);
  }
  return error;
}

int rz_pty_wake_pipe(int fd[2]) {
  pthread_mutex_lock(&spawn_lock);
  int error = make_pipe(fd, true);
  pthread_mutex_unlock(&spawn_lock);
  return error;
}

static _Noreturn void child_fail(int error_pipe, int stage) {
  struct RzPtyIssue issue = {stage, errno};
  while (write(error_pipe, &issue, sizeof(issue)) < 0 && errno == EINTR) {
  }
  _exit(127);
}

/* After fork: no managed code, allocator, stdio, or pthread operations. The
   config and signal data are prepared by the parent. The error record fits
   in PIPE_BUF; CLOEXEC closes its write end on successful execve. */
static _Noreturn void child_exec(const struct RzPtyLaunch *launch, int master,
                                 int slave, const int pipe_fds[2],
                                 const int wake[2],
                                 const struct sigaction *defaults,
                                 const sigset_t *empty) {
  close(master);
  close(pipe_fds[0]);
  close(wake[0]);
  close(wake[1]);
  int error_pipe = pipe_fds[1];
  if (setsid() == -1)
    child_fail(error_pipe, RZ_PTY_SESSION);
  if (ioctl(slave, TIOCSCTTY, 0) == -1 || tcsetpgrp(slave, getpid()) == -1)
    child_fail(error_pipe, RZ_PTY_TERMINAL);
  for (int stream = 0; stream <= STDERR_FILENO; ++stream) {
    if (dup2(slave, stream) == -1)
      child_fail(error_pipe, RZ_PTY_STDIO);
  }
  close(slave);
  if (chdir(launch->cwd) == -1)
    child_fail(error_pipe, RZ_PTY_CWD);
  for (int signo = 1; signo < NSIG; ++signo) {
    if (signo != SIGKILL && signo != SIGSTOP &&
        sigaction(signo, defaults, NULL) == -1)
      child_fail(error_pipe, RZ_PTY_SIGNALS);
  }
  if (sigprocmask(SIG_SETMASK, empty, NULL) == -1)
    child_fail(error_pipe, RZ_PTY_SIGNALS);
  execve(launch->executable, launch->argv, launch->env);
  child_fail(error_pipe, RZ_PTY_EXEC);
}

struct RzPtyIssue rz_pty_spawn(struct RzPtyLaunch *launch, const int wake[2],
                               struct RzPtyChild *child) {
  int master = -1, slave = -1, report[2] = {-1, -1};
  struct RzPtyIssue issue = {RZ_PTY_OPEN, 0};
  struct winsize size = {.ws_row = launch->rows, .ws_col = launch->columns};
  struct sigaction defaults = {.sa_handler = SIG_DFL};
  sigemptyset(&defaults.sa_mask);
  sigset_t all, empty, previous;
  sigfillset(&all);
  sigemptyset(&empty);

  pthread_mutex_lock(&spawn_lock);
  if (openpty(&master, &slave, NULL, NULL, &size)) {
    issue.error = errno;
    goto unlock;
  }
  atomic_fetch_add(&rz_pty_descriptors, 2);
  issue.error = prepare_fd(&master, true);
  if (!issue.error)
    issue.error = prepare_fd(&slave, false);
  if (!issue.error)
    issue.error = make_pipe(report, false);
  if (issue.error)
    goto cleanup;

  issue.stage = RZ_PTY_FORK;
  issue.error = pthread_sigmask(SIG_SETMASK, &all, &previous);
  if (issue.error)
    goto cleanup;
  pid_t child_pid = fork();
  if (!child_pid)
    child_exec(launch, master, slave, report, wake, &defaults, &empty);
  issue.error = child_pid < 0 ? errno : 0;
  pthread_sigmask(SIG_SETMASK, &previous, NULL);
  if (issue.error)
    goto cleanup;
  child->pid = child_pid;
  child->master = master;
  child->error_pipe = report[0];
  rz_pty_close_fd(&slave);
  rz_pty_close_fd(&report[1]);
  pthread_mutex_unlock(&spawn_lock);
  return (struct RzPtyIssue){0};

cleanup:
  rz_pty_close_fd(&master);
  rz_pty_close_fd(&slave);
  rz_pty_close_fd(&report[0]);
  rz_pty_close_fd(&report[1]);
unlock:
  pthread_mutex_unlock(&spawn_lock);
  return issue;
}
