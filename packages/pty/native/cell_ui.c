#include "cell_ui.h"
#include "cell_ui_socket.h"
#include "pty_spawn.h"

#include <CoreFoundation/CoreFoundation.h>
#include <errno.h>
#include <limits.h>
#include <dispatch/dispatch.h>
#include <fcntl.h>
#include <libproc.h>
#include <pthread.h>
#include <spawn.h>
#include <signal.h>
#include <stdio.h>
#include <sys/wait.h>
#include <removefile.h>
#include <rinzu/native_completion.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <sys/proc.h>
#include <sys/proc_info.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

struct Listener {
  int fd;
  struct RzCellUiManager cleanup;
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
  if (listener->cleanup.pid > 0) {
    pid_t pid = (pid_t)listener->cleanup.pid;
    // Normal shutdown has already removed the sockets. Disarm the helper.
    int channel = (int)listener->cleanup.channel;
    write(channel, "\n", 1);
    close(channel);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
      while (waitpid(pid, NULL, 0) < 0 && errno == EINTR) {
      }
    });
  }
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

static pid_t peer_process(int fd) {
  uid_t uid;
  gid_t gid;
  pid_t pid;
  socklen_t length = sizeof(pid);
  if (getpeereid(fd, &uid, &gid) || uid != geteuid() ||
      getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, &pid, &length) || length != sizeof(pid))
    return -1;
  return pid;
}

static bool identify(pid_t pid, struct RzCellUiPeer *out) {
  struct proc_bsdinfo info;
  if (!process_info(pid, &info) || info.pbi_uid != geteuid() || info.e_tdev == (uint32_t)-1)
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

bool rinzu_cell_ui_peer(int32_t fd, struct RzCellUiPeer *out) {
  return identify(peer_process(fd), out);
}

// A tool may run in a private process group, a new session or a nested
// PTY. Walk real parent links only. Never treat a pane's login shell as
// the host of its background jobs, or cross an explicit agent/delegate.
bool rinzu_cell_ui_application(int32_t fd, const char *path, struct RzCellUiPeer *out) {
  pid_t pid = peer_process(fd);
  struct proc_bsdinfo p;
  for (int depth = 0; depth < 64 && pid > 1; ++depth) {
    if (!process_info(pid, &p) || p.pbi_uid != geteuid() || p.pbi_status == SZOMB)
      return false;
    if (depth > 0) {
      // A delegated process may outlive its grant and clear its own
      // environment. Its rzui parent remains until it exits, even after
      // the private owner socket below has been withdrawn.
      if (strcmp(p.pbi_comm, "rzui") == 0)
        return false;
      char owner[PATH_MAX];
      struct stat st;
      if (snprintf(owner, sizeof(owner), "%s.agent-%d", path, pid) >=
              (int)sizeof(owner) ||
          lstat(owner, &st) == 0 || errno != ENOENT)
        return false;
    }
    if (p.e_tdev != (uint32_t)-1) {
      pid_t sid = getsid(pid);
      struct proc_bsdinfo leader;
      if (sid <= 1 || !process_info(sid, &leader))
        return false;
      if (leader.pbi_ppid == (uint32_t)getpid()) {
        if (pid == sid)
          return false;
        if (p.pbi_pgid == (uint32_t)pid && p.e_tpgid == (uint32_t)pid)
          return depth > 0 && identify(pid, out);
      }
    }
    pid = (pid_t)p.pbi_ppid;
  }
  return false;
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

static int send_descriptors(int socket_fd, const int *fds, size_t count) {
  unsigned char success = 0;
  struct iovec iov = {&success, sizeof(success)};
  union {
    struct cmsghdr align;
    unsigned char bytes[CMSG_SPACE(2 * sizeof(int))];
  } control = {0};
  struct msghdr message = {.msg_iov = &iov,
                           .msg_iovlen = 1,
                           .msg_control = control.bytes,
                           .msg_controllen = CMSG_SPACE(count * sizeof(int))};
  struct cmsghdr *ancillary = CMSG_FIRSTHDR(&message);
  ancillary->cmsg_level = SOL_SOCKET;
  ancillary->cmsg_type = SCM_RIGHTS;
  ancillary->cmsg_len = CMSG_LEN(count * sizeof(int));
  memcpy(CMSG_DATA(ancillary), fds, count * sizeof(int));
  ssize_t sent = sendmsg(socket_fd, &message, 0);
  return sent == 1 ? 0 : sent < 0 ? -errno : -EIO;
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
  const int descriptors[] = {events[0], frames[1]};
  result = send_descriptors(socket_fd, descriptors, 2);
  if (result == 0) {
    *out = (struct RzCellUiPipes){frames[0], events[1]};
    frames[0] = -1;
    events[1] = -1;
  }
  close_channels(frames, events);
  return result;
}

// Only the unreaped direct child may attach without a controlling tty.
bool rinzu_cell_ui_child(int32_t fd, int32_t child) {
  struct proc_bsdinfo info;
  return child > 1 && peer_process(fd) == child && process_info(child, &info) &&
         info.pbi_uid == geteuid() && info.pbi_ppid == (uint32_t)getpid() &&
         getsid(child) == child && info.e_tdev == (uint32_t)-1;
}

struct Manager {
  pid_t pid;
  char directory[PATH_MAX];
  int pending[8];
  size_t count;
  bool retired;
};

// Keep a local reference until recvmsg has actually installed each stream
// in the other process. Dropping the last descriptor while SCM_RIGHTS is
// queued can cause a premature EOF when another client connects on Darwin.
bool rinzu_cell_ui_reserved(void *opaque, int32_t channel) {
  struct Manager *manager = opaque;
  unsigned char tag;
  for (;;) {
    ssize_t n = read(channel, &tag, 1);
    if (n < 0 && (errno == EAGAIN || errno == EINTR))
      break;
    if (n == 1 && tag == 'F') {
      manager->retired = true;
      continue;
    }
    if (n != 1 || tag != 'A' || !manager->count) {
      manager->retired = true;
      break;
    }
    close(manager->pending[0]);
    --manager->count;
    memmove(manager->pending, manager->pending + 1, manager->count * sizeof(int));
  }
  return !manager->retired;
}

bool rinzu_cell_ui_forward(void *opaque, int32_t channel, int32_t fd) {
  struct Manager *manager = opaque;
  if (manager->count == sizeof(manager->pending) / sizeof(int))
    return false;
  rz_pty_lock_descriptors();
  int held = fcntl(fd, F_DUPFD_CLOEXEC, 3);
  rz_pty_unlock_descriptors();
  if (held < 0)
    return false;
  if (send_descriptors(channel, &fd, 1) != 0) {
    close(held);
    return false;
  }
  manager->pending[manager->count++] = held;
  return true;
}

// Both helpers receive only a private channel on fd 3. Only the cleanup
// helper needs a blocking read to sleep until the terminal exits.
static int spawn_channel(char *const args[], char *const env[], bool blocking,
                         struct RzCellUiManager *out) {
  posix_spawn_file_actions_t actions;
  posix_spawnattr_t attr;
  int e = posix_spawn_file_actions_init(&actions);
  if (e)
    return -e;
  if ((e = posix_spawnattr_init(&attr))) {
    posix_spawn_file_actions_destroy(&actions);
    return -e;
  }
  int pair[2] = {-1, -1};
  rz_pty_lock_descriptors();
  if (socketpair(AF_UNIX, SOCK_STREAM, 0, pair))
    e = errno;
  else if (rzui_prepare_descriptor(pair[0], true) < 0 || rzui_prepare_descriptor(pair[1], true) < 0)
    e = errno;
  if (!e && blocking && fcntl(pair[1], F_SETFL, 0) < 0)
    e = errno;
  rz_pty_unlock_descriptors();
  if (!e)
    e = posix_spawnattr_setflags(&attr, POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETSID);
  if (!e)
    e = posix_spawn_file_actions_adddup2(&actions, pair[1], 3);
  for (int fd = 0; !e && fd <= 2; ++fd)
    e = posix_spawn_file_actions_addopen(&actions, fd, "/dev/null", O_RDWR, 0);
  pid_t pid;
  if (!e)
    e = posix_spawn(&pid, args[0], &actions, &attr, args, env);
  posix_spawnattr_destroy(&attr);
  posix_spawn_file_actions_destroy(&actions);
  if (pair[1] >= 0)
    close(pair[1]);
  if (e) {
    if (pair[0] >= 0)
      close(pair[0]);
    return -e;
  }
  *out = (struct RzCellUiManager){pid, pair[0]};
  return 0;
}

// The terminal cannot run a finalizer after SIGKILL. One idle child watches
// the lifetime of the private channel, without inheriting either listener.
// Pass only paths from listener_at and the identity of each original socket.
// No scan of /tmp, recursive removal or caller-supplied path on this route.
bool rinzu_cell_ui_guard(void *opaque, void *query) {
  struct Listener *broker = opaque, *listeners[] = {broker, query};
  if (broker->cleanup.pid > 0)
    return false;
  char script[] =
      "IFS= read -r done <&3 && exit 0\n"
      "while [ \"$#\" -ge 2 ]; do\n"
      "  dir=${1%/*}\n"
      "  if [ ! -L \"$dir\" ] && [ -O \"$dir\" ] && [ ! -L \"$1\" ] && [ -S \"$1\" ] &&\n"
      "     [ \"$(/usr/bin/stat -f '%d:%i' \"$1\")\" = \"$2\" ]; then\n"
      "    /bin/rm -f -- \"$1\" && /bin/rmdir -- \"$dir\"\n"
      "  fi\n"
      "  shift 2\n"
      "done\n";
  char ids[2][64];
  char *args[9] = {"/bin/sh", "-c", script, "rinzu-ui-cleanup"};
  char *const env[] = {"PATH=/usr/bin:/bin", NULL};
  for (int i = 0; i < (opaque == query ? 1 : 2); ++i) {
    struct stat st;
    char *path = listeners[i]->address.sun_path;
    if (lstat(path, &st) || !S_ISSOCK(st.st_mode) || st.st_uid != geteuid())
      return false;
    snprintf(ids[i], sizeof(ids[i]), "%d:%llu", st.st_dev, (unsigned long long)st.st_ino);
    args[4 + 2 * i] = path;
    args[5 + 2 * i] = ids[i];
  }
  return spawn_channel(args, env, true, &broker->cleanup) == 0;
}

static int start_manager(const char *tool, const char *path, int64_t sid, int64_t group,
                         const char *sample, const char *dir,
                         struct RzCellUiManager *out) {
  char binary[PATH_MAX + 32], socket_name[PATH_MAX + 32], session[32], tmp[PATH_MAX + 16];
  if (tool[0] != '/' || path[0] != '/' || sid <= 1 ||
      (size_t)snprintf(binary, sizeof(binary), "RINZU_RZUI_TOOL=%s", tool) >= sizeof(binary) ||
      (size_t)snprintf(socket_name, sizeof(socket_name), "RINZU_UI_SOCKET=%s", path) >=
          sizeof(socket_name) ||
      (size_t)snprintf(tmp, sizeof(tmp), "TMPDIR=%s", dir) >= sizeof(tmp))
    return -EINVAL;
  snprintf(session, sizeof(session), "%lld", (long long)sid);
  char host[32];
  snprintf(host, sizeof(host), "%lld", (long long)group);
  char *const args[] = {(char *)tool, group ? "--application-owner" : "--terminal-owner",
                        session, group ? host : (char *)sample, NULL};
  char *const env[] = {binary, socket_name, tmp, "RINZU_EVIDENCE_OUTPUT=/dev/null", NULL};
  return spawn_channel(args, env, false, out);
}

// The terminal owns the parent of the VM staging directory so a killed
// manager cannot strand a script or diagnostics. No caller chooses this path.
static void release_manager(struct Manager *manager) {
  while (manager->count)
    close(manager->pending[--manager->count]);
  removefile(manager->directory, NULL, REMOVEFILE_RECURSIVE);
  free(manager);
}

void *rinzu_cell_ui_manager(const char *tool, const char *path, int64_t sid,
                            int64_t group, const char *sample,
                            struct RzCellUiManager *out) {
  const char *tmp = getenv("TMPDIR");
  struct Manager *manager = calloc(1, sizeof(*manager));
  if (!manager)
    return NULL;
  if ((size_t)snprintf(manager->directory, sizeof(manager->directory), "%s/rinzu-owner.XXXXXX",
                       tmp ? tmp : "/tmp") >= sizeof(manager->directory) ||
      !mkdtemp(manager->directory)) {
    free(manager);
    return NULL;
  }
  if (start_manager(tool, path, sid, group, sample, manager->directory, out)) {
    release_manager(manager);
    return NULL;
  }
  manager->pid = (pid_t)out->pid;
  return manager;
}

bool rinzu_cell_ui_reap(void *opaque, bool stop) {
  struct Manager *manager = opaque;
  pid_t pid = manager->pid;
  pid_t result;
  do {
    result = waitpid(pid, NULL, WNOHANG);
  } while (result < 0 && errno == EINTR);
  if (result != 0) {
    release_manager(manager);
    return true;
  }
  if (!stop)
    return false;
  // The manager handles SIGTERM by stopping its isolated worker and
  // cleaning up. Keep blocking waits off the main application thread.
  kill(pid, SIGTERM);
  dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
    for (int i = 0; i < 200; i++) {
      pid_t done = waitpid(pid, NULL, WNOHANG);
      if (done == pid || (done < 0 && errno == ECHILD)) {
        release_manager(manager);
        return;
      }
      usleep(5000);
    }
    kill(pid, SIGKILL);
    while (waitpid(pid, NULL, 0) < 0 && errno == EINTR) {
    }
    release_manager(manager);
  });
  return true;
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
