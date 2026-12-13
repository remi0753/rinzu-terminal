// Only the Rinzu binding needs the completion ABI. Poll duplicates, never the
// session itself, so a cancelled wait can safely retire on another thread.
#include <dispatch/dispatch.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <rinzu/native_completion.h>
#include <stdlib.h>
#include <unistd.h>

struct Wait {
  rinzu_native_completion_v2_t completion;
  struct pollfd fds[3];
  int wake, timeout;
  _Atomic unsigned references;
};

static void release_wait(struct Wait *wait) {
  if (atomic_fetch_sub(&wait->references, 1) == 1) {
    for (int i = 0; i < 3; i++)
      if (wait->fds[i].fd >= 0)
        close(wait->fds[i].fd);
    close(wait->wake);
    free(wait);
  }
}

static void observe(void *arg) {
  struct Wait *wait = arg;
  while (poll(wait->fds, 3, wait->timeout) < 0 && errno == EINTR) {
  }
  rinzu_native_completion_v2_publish(&wait->completion);
  release_wait(wait);
}

void *rzui_notify_begin(int32_t fd, int32_t extra, int32_t timeout) {
  struct Wait *wait = calloc(1, sizeof(*wait));
  int cancel[2];
  if (!wait || pipe(cancel)) {
    free(wait);
    return NULL;
  }
  for (int i = 0; i < 2; ++i)
    fcntl(cancel[i], F_SETFD, FD_CLOEXEC);
  wait->wake = cancel[1];
  wait->timeout = timeout;
  wait->fds[0] = (struct pollfd){fcntl(fd, F_DUPFD_CLOEXEC, 3), POLLIN, 0};
  wait->fds[1] = (struct pollfd){
      extra < 0 ? -1 : fcntl(extra, F_DUPFD_CLOEXEC, 3), POLLIN, 0};
  wait->fds[2] = (struct pollfd){cancel[0], POLLIN, 0};
  atomic_init(&wait->references, 1);
  if (wait->fds[0].fd < 0 || (extra >= 0 && wait->fds[1].fd < 0)) {
    release_wait(wait);
    return NULL;
  }
  atomic_fetch_add(&wait->references, 1);
  rinzu_native_completion_v2_init(&wait->completion);
  dispatch_async_f(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), wait,
                   observe);
  return wait;
}

void rzui_notify_end(void *opaque) {
  struct Wait *wait = opaque;
  if (!wait)
    return;
  if (!rinzu_native_completion_is_done(&wait->completion.base))
    (void)write(wait->wake, "x", 1);
  release_wait(wait);
}
