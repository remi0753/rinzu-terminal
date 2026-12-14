// Only the Rinzu binding needs the completion ABI. Poll duplicates, never the
// session itself, so a cancelled wait can safely retire on another thread.
#include "../include/client-abi.h"
#include <dispatch/dispatch.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <rinzu/native_completion.h>
#include <stdlib.h>
#include <sys/event.h>
#include <time.h>
#include <unistd.h>

// The binding cannot dereference opaque C output parameters. Both slots
// are read synchronously after the corresponding ABI call succeeds.
rzui_session *rzui_opened_session(rzui_session *const *slot) {
  return *slot;
}

const uint8_t *rzui_event_data(const rzui_event *event) {
  return (const uint8_t *)event;
}

struct Wait {
  rinzu_native_completion_v2_t completion;
  struct pollfd fds[3];
  int wake, timeout;
  int64_t deadline_us;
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

// Only a running animation requests a precise deadline. Watch the input,
// child and cancellation pipes in the same wait, including during a long
// frame interval. The ordinary poll timeout remains a fallback.
static int wait_until(struct Wait *wait) {
  int queue = kqueue();
  if (queue < 0)
    return -1;
  struct kevent changes[4], event;
  int n = 0;
  for (int i = 0; i < 3; ++i) {
    if (wait->fds[i].fd >= 0) {
      EV_SET(&changes[n], wait->fds[i].fd, EVFILT_READ, EV_ADD, 0, 0, NULL);
      n++;
    }
  }
  int64_t remaining = wait->deadline_us - (int64_t)(clock_gettime_nsec_np(CLOCK_UPTIME_RAW) / 1000);
  int result = 0;
  if (remaining > 0) {
    EV_SET(&changes[n], 0, EVFILT_TIMER, EV_ADD | EV_ONESHOT, NOTE_USECONDS | NOTE_CRITICAL,
           remaining, NULL);
    if (kevent(queue, changes, n + 1, &event, 1, NULL) < 0 || (event.flags & EV_ERROR))
      result = -1;
  }
  close(queue);
  return result;
}

static void observe(void *arg) {
  struct Wait *wait = arg;
  if (!wait->deadline_us || wait_until(wait) < 0) {
    while (poll(wait->fds, 3, wait->timeout) < 0 && errno == EINTR) {
    }
  }
  rinzu_native_completion_v2_publish(&wait->completion);
  release_wait(wait);
}

void *rzui_notify_begin(int32_t fd, int32_t extra, int32_t timeout, int64_t deadline_us) {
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
  wait->deadline_us = deadline_us;
  wait->fds[0] = (struct pollfd){fcntl(fd, F_DUPFD_CLOEXEC, 3), POLLIN, 0};
  wait->fds[1] = (struct pollfd){extra < 0 ? -1 : fcntl(extra, F_DUPFD_CLOEXEC, 3), POLLIN, 0};
  wait->fds[2] = (struct pollfd){cancel[0], POLLIN, 0};
  atomic_init(&wait->references, 1);
  if (wait->fds[0].fd < 0 || (extra >= 0 && wait->fds[1].fd < 0)) {
    release_wait(wait);
    return NULL;
  }
  atomic_fetch_add(&wait->references, 1);
  rinzu_native_completion_v2_init(&wait->completion);
  dispatch_async_f(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), wait, observe);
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
