// Exercise the real agent wait when process-watch registration loses the
// race with exit. Only the event is synthetic. waitpid observes a real child.
#include <errno.h>
#include <sys/event.h>

static int registration_error(const struct kevent *changes, struct kevent *result) {
  if (changes[0].filter != EVFILT_PROC)
    return -1;
  *result = changes[0];
  result->flags |= EV_ERROR;
  result->data = ESRCH;
  return 1;
}

#define kevent(queue, changes, count, result, capacity, timeout)                                   \
  ((void)(timeout), registration_error(changes, result))
#include "job.c"
#undef kevent
#include <stdio.h>

int main(void) {
  if (rz_job_init())
    return 2;
  pid_t agent = fork();
  if (agent < 0)
    return 3;
  if (!agent) {
    signal(SIGTERM, SIG_DFL);
    usleep(50000);
    raise(SIGTERM);
    _exit(4);
  }
  int status = reap(agent, 0);
  printf("REAP %d\n", status);
  if (waitpid(agent, NULL, WNOHANG) != -1 || errno != ECHILD)
    return 5;
  return status == 128 + SIGTERM ? 0 : 1;
}
