#include "cell_ui.h"
#include "cell_ui_socket.h"
#include "pty_spawn.h"

#include <CoreFoundation/CoreFoundation.h>
#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <pthread.h>
#include <removefile.h>
#include <rinzu/native_completion.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <sys/proc_info.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

struct Listener {
  int fd;
  char directory[64];
  struct sockaddr_un address;
  rinzu_native_byte_array_t path;
};

/* Called under the same lock as PTY fork. */
static int own_socket(int fd) {
  if (fd < 0)
    return -errno;
  int status = rzui_prepare_descriptor(fd, false);
  if (status < 0) {
    close(fd);
    return status;
  }
  return fd;
}

static void *listener_at(const char *name) {
  struct Listener *listener = calloc(1, sizeof(*listener));
  if (!listener)
    return NULL;
  listener->fd = -1;
  strcpy(listener->directory, "/tmp/rinzu-ui.XXXXXX");
  if (!mkdtemp(listener->directory)) {
    free(listener);
    return NULL;
  }
  listener->address.sun_family = AF_UNIX;
  strlcpy(listener->address.sun_path, listener->directory,
          sizeof(listener->address.sun_path));
  strlcat(listener->address.sun_path, name, sizeof(listener->address.sun_path));
  listener->address.sun_len = SUN_LEN(&listener->address);
  rz_pty_lock_descriptors();
  listener->fd = own_socket(socket(AF_UNIX, SOCK_STREAM, 0));
  rz_pty_unlock_descriptors();
  if (listener->fd < 0 ||
      bind(listener->fd, (struct sockaddr *)&listener->address,
           listener->address.sun_len) < 0 ||
      listen(listener->fd, 8) < 0) {
    rinzu_cell_ui_unlisten(listener);
    return NULL;
  }
  listener->path =
      (rinzu_native_byte_array_t){(uint8_t *)listener->address.sun_path,
                                  strlen(listener->address.sun_path)};
  return listener;
}

void *rinzu_cell_ui_listen(void) { return listener_at("/attach"); }
void *rinzu_cell_ui_query(void) { return listener_at("/query"); }

const rinzu_native_byte_array_t *rinzu_cell_ui_path(void *opaque) {
  struct Listener *listener = opaque;
  return &listener->path;
}

void rinzu_cell_ui_unlisten(void *opaque) {
  struct Listener *listener = opaque;
  if (listener->fd >= 0)
    close(listener->fd);
  // The listener's private mkdtemp directory also owns any prepared commands.
  // removefile walks physical entries and does not follow symbolic links.
  removefile(listener->directory, NULL, REMOVEFILE_RECURSIVE);
  free(listener);
}

int32_t rinzu_cell_ui_accept(void *opaque) {
  struct Listener *listener = opaque;
  rz_pty_lock_descriptors();
  int peer = own_socket(accept(listener->fd, NULL, NULL));
  rz_pty_unlock_descriptors();
  if (peer < 0)
    return peer;
  int enabled = 1;
  if (setsockopt(peer, SOL_SOCKET, SO_NOSIGPIPE, &enabled, sizeof(enabled)) <
      0) {
    int status = -errno;
    close(peer);
    return status;
  }
  return peer;
}

static bool process_info(pid_t pid, struct proc_bsdinfo *out) {
  return pid > 1 && proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, out, sizeof(*out)) ==
                        sizeof(*out);
}

bool rinzu_cell_ui_peer(int32_t fd, struct RzCellUiPeer *out) {
  uid_t uid;
  gid_t gid;
  pid_t pid;
  socklen_t length = sizeof(pid);
  struct proc_bsdinfo info;
  if (getpeereid(fd, &uid, &gid) || uid != geteuid() ||
      getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, &pid, &length) ||
      length != sizeof(pid) || !process_info(pid, &info) ||
      info.pbi_uid != uid || info.e_tdev == (uint32_t)-1)
    return false;
  pid_t session = getsid(pid);
  if (session <= 1)
    return false;
  *out = (struct RzCellUiPeer){pid,
                               session,
                               info.pbi_pgid,
                               info.e_tdev,
                               info.pbi_start_tvsec,
                               info.pbi_start_tvusec};
  return true;
}

bool rinzu_cell_ui_peer_live(int64_t pid, int64_t birth, int64_t micros,
                             int64_t session, int64_t group, int64_t tty) {
  struct proc_bsdinfo info;
  return process_info((pid_t)pid, &info) && getsid((pid_t)pid) == session &&
         info.pbi_pgid == group && info.e_tdev == tty &&
         info.pbi_start_tvsec == (uint64_t)birth &&
         info.pbi_start_tvusec == (uint64_t)micros;
}

bool rinzu_cell_ui_query_live(int64_t pid, int64_t birth, int64_t micros,
                              int64_t session, int64_t group, int64_t tty) {
  struct proc_bsdinfo leader;
  return process_info((pid_t)session, &leader) &&
         getsid((pid_t)session) == session && leader.e_tdev == tty &&
         leader.e_tpgid == group &&
         rinzu_cell_ui_peer_live(pid, birth, micros, session, group, tty);
}

static int make_channels(int frames[2], int events[2]) {
  if (pipe(frames) || pipe(events))
    return -errno;
  for (size_t end = 0; end < 2; end++) {
    int result = rzui_prepare_descriptor(frames[end], end == 1);
    if (result == 0)
      result = rzui_prepare_descriptor(events[end], end == 1);
    if (result < 0)
      return result;
  }
  return 0;
}

static void close_channels(const int frames[2], const int events[2]) {
  for (size_t end = 0; end < 2; end++) {
    if (frames[end] >= 0)
      close(frames[end]);
    if (events[end] >= 0)
      close(events[end]);
  }
}

int32_t rinzu_cell_ui_handoff(int32_t socket_fd, struct RzCellUiPipes *out) {
  int frames[2] = {-1, -1};
  int events[2] = {-1, -1};
  rz_pty_lock_descriptors();
  int result = make_channels(frames, events);
  if (result < 0)
    close_channels(frames, events);
  rz_pty_unlock_descriptors();
  if (result < 0)
    return result;
  unsigned char success = 0;
  struct iovec iov = {&success, sizeof(success)};
  union {
    struct cmsghdr align;
    unsigned char bytes[CMSG_SPACE(2 * sizeof(int))];
  } control = {0};
  struct msghdr message = {.msg_iov = &iov,
                           .msg_iovlen = 1,
                           .msg_control = control.bytes,
                           .msg_controllen = sizeof(control.bytes)};
  struct cmsghdr *ancillary = CMSG_FIRSTHDR(&message);
  ancillary->cmsg_level = SOL_SOCKET;
  ancillary->cmsg_type = SCM_RIGHTS;
  ancillary->cmsg_len = CMSG_LEN(2 * sizeof(int));
  const int descriptors[] = {events[0], frames[1]};
  memcpy(CMSG_DATA(ancillary), descriptors, sizeof(descriptors));
  ssize_t sent = sendmsg(socket_fd, &message, 0);
  if (sent != 1) {
    result = sent < 0 ? -errno : -EIO;
    goto finish;
  }
  *out = (struct RzCellUiPipes){frames[0], events[1]};
  frames[0] = -1;
  events[1] = -1;
finish:
  close_channels(frames, events);
  return result;
}

int32_t rinzu_cell_ui_connect(const uint8_t *path, size_t length) {
  rz_pty_lock_descriptors();
  int fd = rzui_socket_open();
  rz_pty_unlock_descriptors();
  if (fd < 0)
    return fd;
  int status = rzui_socket_connect(fd, path, length);
  if (status == 0)
    return fd;
  close(fd);
  return status;
}

int32_t rinzu_cell_ui_receive_pipes(int32_t fd, struct RzCellUiPipes *out) {
  int pipes[2];
  rz_pty_lock_descriptors();
  int status = rzui_socket_receive_pipes(fd, pipes);
  rz_pty_unlock_descriptors();
  if (status == 1)
    *out = (struct RzCellUiPipes){pipes[0], pipes[1]};
  return status;
}

static _Thread_local uint8_t read_buffer[16384];
static _Thread_local rinzu_native_byte_array_t read_span;

int32_t rinzu_cell_ui_read(int32_t fd, int32_t maximum) {
  if (maximum < 1 || (size_t)maximum > sizeof(read_buffer))
    return -EINVAL;
  ssize_t n = read(fd, read_buffer, (size_t)maximum);
  read_span = (rinzu_native_byte_array_t){read_buffer, n > 0 ? (size_t)n : 0};
  return n < 0 ? -errno : (int32_t)n;
}

const rinzu_native_byte_array_t *rinzu_cell_ui_bytes(void) {
  return &read_span;
}

int32_t rinzu_cell_ui_write(int32_t fd, const uint8_t *bytes, size_t length,
                            int32_t offset) {
  if (offset < 0 || (size_t)offset >= length || length > 1048576 + 12)
    return -EINVAL;
  ssize_t n = write(fd, bytes + offset, length - (size_t)offset);
  return n < 0 ? -errno : (int32_t)n;
}

void rinzu_cell_ui_close(int32_t fd) { close(fd); }

int64_t rinzu_cell_ui_uptime_ns(void) {
  return (int64_t)clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
}

/* This watch lives on the UI thread and holds its own copy of the descriptor
   until any outstanding read wait is retired. */
struct ReadWatch {
  CFFileDescriptorRef descriptor;
  CFRunLoopSourceRef source;
  CFRunLoopTimerRef timer;
  rinzu_native_completion_v2_t completion;
};

static void finish_read_wait(struct ReadWatch *watch) {
  if (watch->timer &&
      !rinzu_native_completion_is_done(&watch->completion.base)) {
    CFFileDescriptorDisableCallBacks(watch->descriptor,
                                     kCFFileDescriptorReadCallBack);
    CFRunLoopTimerInvalidate(watch->timer);
    rinzu_native_completion_v2_publish(&watch->completion);
  }
}

static void readable(CFFileDescriptorRef descriptor, CFOptionFlags flags,
                     void *context) {
  (void)descriptor;
  (void)flags;
  finish_read_wait(context);
}

static void read_deadline(CFRunLoopTimerRef timer, void *context) {
  (void)timer;
  finish_read_wait(context);
}

int32_t rinzu_cell_ui_listener_fd(void *raw) {
  struct Listener *listener = raw;
  return listener->fd;
}

void *rinzu_cell_ui_watch_read(int32_t fd) {
  if (!pthread_main_np() || fd < 0)
    return NULL;
  struct ReadWatch *watch = calloc(1, sizeof(*watch));
  if (!watch)
    return NULL;
  int watched = fcntl(fd, F_DUPFD_CLOEXEC, STDERR_FILENO + 1);
  if (watched < 0) {
    free(watch);
    return NULL;
  }
  CFFileDescriptorContext context = {0, watch, NULL, NULL, NULL};
  watch->descriptor = CFFileDescriptorCreate(kCFAllocatorDefault, watched, true,
                                             readable, &context);
  if (!watch->descriptor)
    close(watched);
  if (watch->descriptor)
    watch->source = CFFileDescriptorCreateRunLoopSource(kCFAllocatorDefault,
                                                        watch->descriptor, 0);
  if (!watch->source) {
    rinzu_cell_ui_unwatch_read(watch);
    return NULL;
  }
  CFRunLoopAddSource(CFRunLoopGetMain(), watch->source, kCFRunLoopCommonModes);
  return watch;
}

void *rinzu_cell_ui_begin_read_wait(void *raw, int64_t millis) {
  struct ReadWatch *watch = raw;
  if (watch->timer || millis <= 0 || millis > 1000)
    return NULL;
  CFRunLoopTimerContext context = {0, watch, NULL, NULL, NULL};
  watch->timer = CFRunLoopTimerCreate(
      kCFAllocatorDefault, CFAbsoluteTimeGetCurrent() + (double)millis / 1000.0,
      0, 0, 0, read_deadline, &context);
  if (!watch->timer)
    return NULL;
  rinzu_native_completion_v2_init(&watch->completion);
  CFRunLoopAddTimer(CFRunLoopGetMain(), watch->timer, kCFRunLoopCommonModes);
  CFFileDescriptorEnableCallBacks(watch->descriptor,
                                  kCFFileDescriptorReadCallBack);
  return &watch->completion;
}

void rinzu_cell_ui_end_read_wait(void *raw) {
  struct ReadWatch *watch = raw;
  if (watch->timer) {
    finish_read_wait(watch);
    CFRelease(watch->timer);
    watch->timer = NULL;
  }
}

void rinzu_cell_ui_unwatch_read(void *raw) {
  struct ReadWatch *watch = raw;
  rinzu_cell_ui_end_read_wait(watch);
  if (watch->source) {
    CFRunLoopSourceInvalidate(watch->source);
    CFRelease(watch->source);
  }
  if (watch->descriptor) {
    CFFileDescriptorInvalidate(watch->descriptor);
    CFRelease(watch->descriptor);
  }
  free(watch);
}
