// Shared by the PTY listeners and librzui. Only the location is discovered
// here. The terminal still authenticates every operation against a live pane.
#include "cell_ui_socket.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <libproc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/proc.h>
#include <sys/proc_info.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

enum { path_size = sizeof(((struct sockaddr_un *)0)->sun_path) };

struct Location {
  struct proc_bsdinfo process;
  char path[path_size];
};

static bool process(pid_t pid, struct proc_bsdinfo *info) {
  return pid > 1 &&
         proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, info, sizeof(*info)) ==
             sizeof(*info) &&
         info->pbi_uid == geteuid() && info->pbi_status != SZOMB;
}

static int private_directory(const char *path) {
  struct stat st;
  if (lstat(path, &st))
    return -errno;
  if (!S_ISDIR(st.st_mode) || st.st_uid != geteuid() ||
      (st.st_mode & 0777) != 0700)
    return -EPROTO;
  return 0;
}

// Never enumerate /tmp. A directory owned by another account or a symbolic
// link at this well-known location is a hard failure, including at startup.
static int registry(char *root, bool create) {
  snprintf(root, path_size, "/tmp/rinzu-ui-%u", geteuid());
  if (create && mkdir(root, 0700) && errno != EEXIST)
    return -errno;
  return private_directory(root);
}

// Separate directories preserve the independent lifetime of the optional
// query listener and the drawing socket (including its private commands).
static bool directory(char *dst, size_t size, const char *root,
                      const struct proc_bsdinfo *p, bool query) {
  int n = snprintf(dst, size, "%s/%u.%llu.%llu.%c", root, p->pbi_pid,
                   (unsigned long long)p->pbi_start_tvsec,
                   (unsigned long long)p->pbi_start_tvusec, query ? 'q' : 'a');
  return n > 0 && (size_t)n < size;
}

int rzui_listener_directory(char *path, size_t size, bool query) {
  char root[path_size];
  struct proc_bsdinfo p;
  if (registry(root, true) || !process(getpid(), &p) ||
      !directory(path, size, root, &p, query))
    return -1;
  // Never reuse or remove an entry that was already present.
  return mkdir(path, 0700);
}

static int location(const char *root, struct Location *loc, bool query) {
  if (!directory(loc->path, sizeof(loc->path), root, &loc->process, query))
    return -EINVAL;
  int result = private_directory(loc->path);
  if (result)
    return result;
  if (strlcat(loc->path, query ? "/query" : "/attach", sizeof(loc->path)) >=
      sizeof(loc->path))
    return -EINVAL;
  return 0;
}

// Consult the *nearest* registered ancestor. Missing or damaged endpoints
// must never divert a call to the other half or to an outer terminal.
static int ancestor(const char *root, struct Location *loc, bool query) {
  pid_t pid = getpid();
  for (int depth = 0; depth < 64 && pid > 1; ++depth) {
    if (!process(pid, &loc->process))
      break;
    int result = location(root, loc, query);
    if (result != -ENOENT)
      return result;
    int other = location(root, loc, !query);
    if (other == 0)
      return query ? -ENOTSUP : -ESTALE;
    if (other != -ENOENT)
      return other;
    pid = (pid_t)loc->process.pbi_ppid;
  }
  return -ENOENT;
}

// A hostile registration can point at a real socket. Check the actual peer
// and process incarnation after connect, before sending even the probe.
static int verified_connect(const char *path,
                            const struct proc_bsdinfo *expected) {
  struct stat st;
  if (lstat(path, &st))
    return -errno;
  if (!S_ISSOCK(st.st_mode) || st.st_uid != geteuid())
    return -EINVAL;
  int fd = rzui_socket_open();
  if (fd < 0)
    return fd;
  int result = rzui_socket_connect(fd, (const uint8_t *)path, strlen(path));
  if (result == 0) {
    pid_t peer = 0;
    socklen_t size = sizeof(peer);
    struct proc_bsdinfo current;
    if (getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, &peer, &size) ||
        size != sizeof(peer) || !process(peer, &current) ||
        current.pbi_pid != expected->pbi_pid ||
        current.pbi_start_tvsec != expected->pbi_start_tvsec ||
        current.pbi_start_tvusec != expected->pbi_start_tvusec)
      result = -EPROTO;
  }
  if (result == 0)
    return fd;
  close(fd);
  return result;
}

// A detached server can discover that a terminal is running, but lacks a
// pane. Do not send any bytes or select the first/last available terminal.
static int unbound(const char *root) {
  int directory_fd =
      open(root, O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC | O_RDONLY);
  if (directory_fd < 0)
    return -errno;
  struct stat st;
  if (fstat(directory_fd, &st) || st.st_uid != geteuid() ||
      (st.st_mode & 0777) != 0700) {
    close(directory_fd);
    return -EPROTO;
  }
  DIR *dir = fdopendir(directory_fd);
  if (!dir) {
    int error = errno;
    close(directory_fd);
    return -error;
  }
  int status = -ENOENT;
  for (int count = 0; count < 512; ++count) {
    struct dirent *entry = readdir(dir);
    if (!entry)
      break;
    const char *name = entry->d_name;
    if (*name < '1' || *name > '9')
      continue;
    char *end;
    long pid = strtol(name, &end, 10);
    struct Location loc;
    if (pid <= 1 || pid > INT32_MAX || *end != '.' ||
        !process((pid_t)pid, &loc.process) ||
        !directory(loc.path, sizeof(loc.path), root, &loc.process, true) ||
        strcmp(loc.path + strlen(root) + 1, name) || location(root, &loc, true))
      continue;
    int fd = verified_connect(loc.path, &loc.process);
    if (fd >= 0) {
      close(fd);
      status = -ENOTTY;
      break;
    }
    if (fd == -EPERM || fd == -EACCES) {
      status = fd;
      break;
    }
  }
  closedir(dir);
  return status;
}

static int find_terminal(struct Location *loc, bool query) {
  char root[path_size];
  int result = registry(root, false);
  if (result == 0) {
    result = ancestor(root, loc, query);
    if (result == -ENOENT)
      result = unbound(root);
  }
  return result;
}

const char *rzui_discover_attach(void) {
  static _Thread_local struct Location loc;
  char root[path_size];
  // An explicit owner must have a direct host. Never probe another host
  // to construct or validate its private address.
  if (registry(root, false) || ancestor(root, &loc, false))
    return "";
  return loc.path;
}

int rzui_discover_connection(bool query) {
  struct Location loc;
  int result = find_terminal(&loc, query);
  if (result == -ENOENT || result == -ENOTSUP)
    return query ? -7 : -1;
  if (result == 0)
    result = verified_connect(loc.path, &loc.process);
  if (result >= 0)
    return result;
  if (result == -EPERM || result == -EACCES)
    return -4;
  if (result == -ECONNREFUSED)
    return -5;
  if (result == -ENOTTY || result == -EPROTO)
    return -6;
  return -1;
}
