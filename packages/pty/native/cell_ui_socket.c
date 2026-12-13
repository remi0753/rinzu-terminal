#include "cell_ui_socket.h"

#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

int rzui_prepare_descriptor(int fd, bool writing) {
  int flags = fcntl(fd, F_GETFL);
  if (flags < 0 || fcntl(fd, F_SETFD, FD_CLOEXEC) < 0 ||
      fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0 ||
      (writing && fcntl(fd, F_SETNOSIGPIPE, 1) < 0))
    return -errno;
  return 0;
}

int rzui_socket_open(void) {
  int fd = socket(AF_UNIX, SOCK_STREAM, 0);
  if (fd < 0)
    return -errno;
  int status = rzui_prepare_descriptor(fd, false);
  int enabled = 1;
  if (status == 0 &&
      setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &enabled, sizeof(enabled)) < 0)
    status = -errno;
  if (status == 0)
    return fd;
  close(fd);
  return status;
}

int rzui_socket_connect(int fd, const uint8_t *path, size_t length) {
  struct sockaddr_un address = {.sun_family = AF_UNIX};
  if (length == 0 || length >= sizeof(address.sun_path) ||
      memchr(path, 0, length))
    return -EINVAL;
  memcpy(address.sun_path, path, length);
  address.sun_len = SUN_LEN(&address);
  uid_t uid;
  gid_t gid;
  if (connect(fd, (struct sockaddr *)&address, address.sun_len) < 0 ||
      getpeereid(fd, &uid, &gid) < 0)
    return -errno;
  return uid == geteuid() ? 0 : -EACCES;
}

int rzui_socket_receive_pipes(int fd, int pipes[2]) {
  unsigned char status;
  struct iovec iov = {&status, sizeof(status)};
  union {
    struct cmsghdr align;
    unsigned char bytes[CMSG_SPACE(2 * sizeof(int))];
  } control = {0};
  struct msghdr message = {.msg_iov = &iov,
                           .msg_iovlen = 1,
                           .msg_control = control.bytes,
                           .msg_controllen = sizeof(control.bytes)};
  int descriptors[2] = {-1, -1};
  size_t count = 0;
  ssize_t n = recvmsg(fd, &message, 0);
  int result = -EPROTO;
  if (n < 0) {
    result = errno == EAGAIN || errno == EINTR ? 0 : -errno;
    goto finish;
  }
  if (n == 0) {
    result = -ECONNRESET;
    goto finish;
  }
  for (struct cmsghdr *item = CMSG_FIRSTHDR(&message); item;
       item = CMSG_NXTHDR(&message, item)) {
    if (item->cmsg_level != SOL_SOCKET || item->cmsg_type != SCM_RIGHTS ||
        item->cmsg_len < CMSG_LEN(0))
      continue;
    size_t received = (item->cmsg_len - CMSG_LEN(0)) / sizeof(int);
    for (size_t i = 0; i < received; i++) {
      int transferred;
      memcpy(&transferred, CMSG_DATA(item) + i * sizeof(int), sizeof(int));
      if (count < 2)
        descriptors[count] = transferred;
      else
        close(transferred);
      count++;
    }
  }
  if (status != 0) {
    result = status == 1 ? -EACCES : status == 2 ? -EBUSY : -EPROTO;
  } else if (count == 2 && !(message.msg_flags & MSG_CTRUNC)) {
    result = rzui_prepare_descriptor(descriptors[0], false);
    if (result == 0)
      result = rzui_prepare_descriptor(descriptors[1], true);
    if (result == 0) {
      pipes[0] = descriptors[0];
      pipes[1] = descriptors[1];
      result = 1;
    }
  }
finish:
  if (result != 1) {
    for (size_t i = 0; i < 2; i++) {
      if (descriptors[i] >= 0)
        close(descriptors[i]);
    }
  }
  return result;
}
