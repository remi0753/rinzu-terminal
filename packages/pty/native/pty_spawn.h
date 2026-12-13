#ifndef RINZU_TERMINAL_PTY_SPAWN_H
#define RINZU_TERMINAL_PTY_SPAWN_H

#include "pty.h"
#include <stdatomic.h>
#include <sys/types.h>

struct RzPtyLaunch {
  char *storage;
  const char *executable, *cwd;
  char *argv[RZ_PTY_MAX_ARGS + 2];
  char *env[RZ_PTY_MAX_ENV + 1];
  char argv0[1025];
  unsigned short rows, columns;
};

struct RzPtyChild {
  pid_t pid;
  int master, error_pipe;
};

struct RzPtyIssue {
  int32_t stage, error;
};

extern _Atomic int64_t rz_pty_descriptors;

void rz_pty_lock_descriptors(void);
void rz_pty_unlock_descriptors(void);
void rz_pty_close_fd(int *fd);
int rz_pty_wake_pipe(int fd[2]);
struct RzPtyIssue rz_pty_spawn(struct RzPtyLaunch *launch, const int wake[2],
                               struct RzPtyChild *child);

#endif
