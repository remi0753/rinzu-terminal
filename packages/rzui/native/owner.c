#include "owner.h"
#include "job.h"

#include <crt_externs.h>
#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <poll.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <sys/proc.h>
#include <sys/proc_info.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>

static bool info(pid_t pid, struct proc_bsdinfo *p) {
  return pid > 1 &&
         proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, p, sizeof(*p)) == sizeof(*p) &&
         p->pbi_uid == geteuid() && p->pbi_status != SZOMB;
}

// Check the controlling terminal even if stdin or stdout is a pipe.
static bool foreground(struct proc_bsdinfo *self) {
  return info(getpid(), self) && self->e_tdev != (uint32_t)-1 &&
         self->pbi_pgid > 1 && self->e_tpgid == self->pbi_pgid;
}

static bool member(pid_t pid, const struct proc_bsdinfo *self,
                   struct proc_bsdinfo *other) {
  return info(pid, other) && other->e_tdev == self->e_tdev &&
         other->pbi_pgid == self->pbi_pgid &&
         other->e_tpgid == self->pbi_pgid && getsid(pid) == getsid(0);
}

static int local_fd(int fd) {
  int on = 1;
  if (fd < 0)
    return -1;
  if (fcntl(fd, F_SETFD, FD_CLOEXEC) < 0 ||
      fcntl(fd, F_SETFL, O_NONBLOCK) < 0 ||
      setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &on, sizeof(on))) {
    close(fd);
    return -1;
  }
  return fd;
}

static bool endpoint(struct sockaddr_un *un, const char *path) {
  if (!path || *path != '/' ||
      strlcpy(un->sun_path, path, sizeof(un->sun_path)) >= sizeof(un->sun_path))
    return false;
  un->sun_family = AF_UNIX;
  un->sun_len = SUN_LEN(un);
  return true;
}

// A delegated job is the unreaped session leader we started ourselves.
// A normal agent and all its clients must still be in our foreground group.
static bool detached_member(pid_t pid, pid_t leader, struct proc_bsdinfo *p) {
  return leader > 1 && info(pid, p) && p->e_tdev == (uint32_t)-1 &&
         p->pbi_pgid == (uint32_t)leader && getsid(pid) == leader;
}

static pid_t delegated;
static struct stat pane;

int32_t rz_owner_bind(const char *address) {
  struct proc_bsdinfo self;
  struct sockaddr_un un = {0};
  const char *path = getenv("RINZU_UI_SOCKET");
  if (!path || lstat(path, &pane) || !S_ISSOCK(pane.st_mode) ||
      pane.st_uid != geteuid() || !foreground(&self) || !endpoint(&un, address))
    return -1;
  int fd = local_fd(socket(AF_UNIX, SOCK_STREAM, 0));
  if (fd < 0)
    return -1;
  if (!bind(fd, (struct sockaddr *)&un, un.sun_len)) {
    if (!chmod(address, 0600) && !listen(fd, 8))
      return fd;
    unlink(address);
  }
  close(fd);
  return -1;
}

// Inherit only stdio. A delegated program gets its own session and
// no controlling terminal. The owner always stays in the foreground.
int32_t rz_owner_spawn(const uint8_t *arguments, size_t bytes,
                       const char *address, int32_t detached) {
  if (!bytes || bytes > 65536 || arguments[bytes - 1] || !*arguments ||
      setenv("RINZU_RZUI_OWNER", address, 1) ||
      setenv("RINZU_RZUI_DELEGATED", detached ? "1" : "0", 1))
    return -1;
  char *argv[257];
  size_t n = 0;
  for (size_t i = 0; i < bytes;) {
    if (n == 256)
      return -1;
    argv[n++] = (char *)arguments + i;
    i += strlen(argv[n - 1]) + 1;
  }
  argv[n] = NULL;
  posix_spawn_file_actions_t actions;
  posix_spawnattr_t attr;
  if (posix_spawn_file_actions_init(&actions))
    return -1;
  if (posix_spawnattr_init(&attr)) {
    posix_spawn_file_actions_destroy(&actions);
    return -1;
  }
  pid_t child;
  int e = posix_spawnattr_setflags(
      &attr, POSIX_SPAWN_CLOEXEC_DEFAULT | (detached ? POSIX_SPAWN_SETSID : 0));
  for (int fd = 0; !e && fd <= 2; ++fd)
    e = posix_spawn_file_actions_addinherit_np(&actions, fd);
  if (!e)
    e = posix_spawnp(&child, argv[0], &actions, &attr, argv, *_NSGetEnviron());
  posix_spawnattr_destroy(&attr);
  posix_spawn_file_actions_destroy(&actions);
  if (!e && detached)
    delegated = child;
  return e ? -1 : child;
}

// An implicit owner is pinned to the original foreground application.
// Tool processes may have their own session, but must remain descendants.
static struct proc_bsdinfo application;

static bool application_live(pid_t session) {
  struct proc_bsdinfo p;
  pid_t host = (pid_t)application.pbi_pid;
  return info(host, &p) && getsid(host) == session && p.pbi_pgid == application.pbi_pid &&
         p.e_tdev != (uint32_t)-1 && p.e_tdev == application.e_tdev &&
         p.e_tpgid == application.pbi_pid &&
         p.pbi_start_tvsec == application.pbi_start_tvsec &&
         p.pbi_start_tvusec == application.pbi_start_tvusec;
}

int32_t rz_owner_live(int32_t agent) {
  if (agent < -1) {
    struct pollfd channel = {3, POLLIN, 0};
    return !rz_job_interrupted() && (!application.pbi_pid || application_live(-agent)) &&
           poll(&channel, 1, 0) >= 0 &&
           !(channel.revents & (POLLHUP | POLLERR | POLLNVAL));
  }
  struct proc_bsdinfo self, child;
  struct stat st;
  const char *path = getenv("RINZU_UI_SOCKET");
  // This direct child is not reaped until authority has been revoked.
  return !rz_job_interrupted() && path && !lstat(path, &st) &&
         st.st_dev == pane.st_dev && st.st_ino == pane.st_ino &&
         foreground(&self) &&
         (delegated
              ? delegated == agent && detached_member(agent, agent, &child)
              : member(agent, &self, &child)) &&
         child.pbi_ppid == (uint32_t)getpid();
}

int32_t rz_owner_accept(int32_t listener) {
  return local_fd(accept(listener, NULL, NULL));
}

static bool peer_pid(int fd, pid_t *pid) {
  uid_t user;
  gid_t group;
  socklen_t bytes = sizeof(*pid);
  return !getpeereid(fd, &user, &group) && user == geteuid() &&
         !getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, pid, &bytes) &&
         bytes == sizeof(*pid) && *pid > 1;
}

int32_t rz_owner_same(int32_t first, int32_t second) {
  pid_t a, b;
  return peer_pid(first, &a) && peer_pid(second, &b) && a == b;
}

static bool descendant(pid_t pid, pid_t root, const struct proc_bsdinfo *self,
                       pid_t session) {
  struct proc_bsdinfo p;
  for (int i = 0; i < 64 && pid > 1; ++i) {
    if (!(session ? detached_member(pid, session, &p) : member(pid, self, &p)))
      return false;
    if (pid == root)
      return true;
    pid = (pid_t)p.pbi_ppid;
  }
  return false;
}

// Return the process incarnation to bind partial requests and waiters to
// their original peer. No pathname, ID or inherited environment is a grant.
int64_t rz_owner_peer(int32_t fd, int32_t agent) {
  struct proc_bsdinfo self, p;
  pid_t pid;
  if (!peer_pid(fd, &pid))
    return 0;
  // The terminal sent the already authenticated stream over a private
  // socketpair. Check the process incarnation, tty and foreground again
  // when a fragmented request completes and before applying an edit.
  if (agent < -1 && application.pbi_pid) {
    if (!info(pid, &p))
      return 0;
    pid_t parent = (pid_t)p.pbi_ppid;
    for (int depth = 1; depth < 64 && parent != (pid_t)application.pbi_pid; ++depth) {
      if (!info(parent, &self))
        return 0;
      parent = (pid_t)self.pbi_ppid;
    }
    if (parent != (pid_t)application.pbi_pid || !application_live(-agent))
      return 0;
  } else if (agent < -1) {
    if (!info(pid, &p) || getsid(pid) != -agent || !info(-agent, &self) ||
        getsid(-agent) != -agent || p.e_tdev == (uint32_t)-1 || p.e_tdev != self.e_tdev ||
        p.pbi_pgid <= 1 || p.pbi_pgid != self.e_tpgid || p.pbi_pgid != p.e_tpgid)
      return 0;
  } else if (!foreground(&self) ||
             !(delegated ? detached_member(pid, delegated, &p)
                         : member(pid, &self, &p)) ||
             !descendant(pid, agent, &self, delegated))
    return 0;
  return (int64_t)p.pbi_start_tvsec * 1000000 + p.pbi_start_tvusec;
}

// Distinguish an OS refusal from a stale socket or an incompatible host.
// Preserve the error before closing the stream.
static int connection_error(void) {
  if (errno == EPERM || errno == EACCES)
    return -4;
  // A dead listener can leave its socket inode behind after an abrupt exit.
  return errno == ECONNREFUSED ? -5 : -1;
}

int32_t rz_query_connect(const char *address) {
  struct sockaddr_un un = {0};
  struct stat st;
  if (!endpoint(&un, address))
    return -1;
  if (lstat(address, &st))
    return connection_error();
  if (!S_ISSOCK(st.st_mode) || st.st_uid != geteuid())
    return -1;
  int fd = local_fd(socket(AF_UNIX, SOCK_STREAM, 0));
  uid_t user;
  gid_t group;
  if (fd < 0)
    return connection_error();
  if (connect(fd, (struct sockaddr *)&un, un.sun_len)) {
    int result = connection_error();
    close(fd);
    return result;
  }
  if (getpeereid(fd, &user, &group) || user != geteuid()) {
    close(fd);
    return -1;
  }
  return fd;
}

int32_t rz_keep_connect(const char *address, int32_t show, int32_t app) {
  struct proc_bsdinfo self;
  if (!app && !foreground(&self))
    return -1;
  int fd = rz_query_connect(address);
  if (fd < 0)
    return fd;
  struct pollfd wait = {fd, POLLIN, 0};
  unsigned char reply = 1;
  const char *request =
      app ? (show ? "RZUA\x01" : "RZUT\x01") : (show ? "RZUK\x01" : "RZUC\x01");
  if (write(fd, request, 5) == 5 && poll(&wait, 1, 1500) > 0 &&
      read(fd, &reply, 1) == 1 && reply == 0)
    return fd;
  close(fd);
  if (reply == 3)
    return -3;
  return reply == 2 ? -2 : -1;
}

// The inherited endpoint is never a pathname or a listening socket.
int32_t rz_keep_inherited(int32_t group) {
  if (group && !info(group, &application))
    return 0;
  struct proc_bsdinfo self;
  int type;
  socklen_t size = sizeof(type);
  return info(getpid(), &self) && getsid(0) == getpid() && self.e_tdev == (uint32_t)-1 &&
         getsockopt(3, SOL_SOCKET, SO_TYPE, &type, &size) == 0 && type == SOCK_STREAM &&
         local_fd(3) == 3;
}

int32_t rz_keep_accept(void) {
  unsigned char tag;
  struct iovec iov = {&tag, 1};
  union {
    struct cmsghdr align;
    unsigned char bytes[CMSG_SPACE(sizeof(int))];
  } control = {0};
  struct msghdr message = {.msg_iov = &iov,
                           .msg_iovlen = 1,
                           .msg_control = control.bytes,
                           .msg_controllen = sizeof(control.bytes)};
  ssize_t n = recvmsg(3, &message, MSG_DONTWAIT);
  if (n < 0 && (errno == EAGAIN || errno == EINTR))
    return -1;
  // -2 is terminal for the initial stream. In particular an early
  // disconnect must not promote the next control call into a show.
  struct cmsghdr *c = CMSG_FIRSTHDR(&message);
  if (n != 1 || !c || c->cmsg_level != SOL_SOCKET || c->cmsg_type != SCM_RIGHTS ||
      c->cmsg_len != CMSG_LEN(sizeof(int)))
    return -2;
  int fd;
  memcpy(&fd, CMSG_DATA(c), sizeof(fd));
  // Release the terminal's duplicate once the descriptor is installed.
  // Only the receiving process can signal readiness to the caller.
  fd = local_fd(fd);
  if (write(3, "A", 1) != 1 || fd < 0 || write(fd, &tag, 1) != 1) {
    if (fd >= 0)
      close(fd);
    return -2;
  }
  return fd;
}

int32_t rz_owner_connect(const char *address) {
  struct sockaddr_un un = {0};
  struct proc_bsdinfo self;
  pid_t session = getsid(0);
  bool normal = foreground(&self);
  if ((!normal && !detached_member(getpid(), session, &self)) ||
      !endpoint(&un, address))
    return -1;
  int fd = local_fd(socket(AF_UNIX, SOCK_STREAM, 0));
  if (fd < 0)
    return -1;
  pid_t pid;
  if (connect(fd, (struct sockaddr *)&un, un.sun_len) || !peer_pid(fd, &pid) ||
      (normal ? !descendant(getppid(), pid, &self, 0)
              : !descendant(getpid(), session, &self, session) ||
                    !detached_member(session, session, &self) ||
                    self.pbi_ppid != (uint32_t)pid)) {
    close(fd);
    return -1;
  }
  return fd;
}

static _Thread_local uint8_t chunk[32768];
static _Thread_local rinzu_native_byte_array_t span;

int32_t rz_owner_read(int32_t fd) {
  ssize_t n = read(fd, chunk, sizeof(chunk));
  if (n < 0)
    return errno == EINTR || errno == EAGAIN ? -2 : -1;
  span = (rinzu_native_byte_array_t){chunk, (size_t)n};
  return (int32_t)n;
}

const rinzu_native_byte_array_t *rz_owner_chunk(void) { return &span; }

int32_t rz_owner_write(int32_t fd, const uint8_t *data, size_t length, int32_t timeout) {
  int64_t until = rz_job_time() + (int64_t)timeout * 1000000;
  while (length) {
    ssize_t n = write(fd, data, length);
    if (n > 0) {
      length -= (size_t)n;
      data += n;
      continue;
    }
    if (n < 0 && errno == EINTR)
      continue;
    if (n >= 0 || errno != EAGAIN)
      return -1;
    int remaining = (int)((until - rz_job_time()) / 1000000);
    struct pollfd waiting = {fd, POLLOUT, 0};
    if (remaining <= 0 || poll(&waiting, 1, remaining) <= 0)
      return -1;
  }
  return 0;
}

int32_t rz_owner_send(int32_t fd, const uint8_t *data, size_t length, int32_t timeout) {
  if (rz_owner_write(fd, data, length, timeout))
    return -1;
  return shutdown(fd, SHUT_WR);
}
