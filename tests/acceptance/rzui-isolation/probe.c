// This executable only runs in the private test directory. Probe the OS
// policies independently of the script parser, then emulate a broken sender.
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/sysctl.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static int permitted(const char *action, const char *value) {
  if (!strcmp(action, "read")) {
    int fd = open(value, O_RDONLY | O_NOCTTY | O_NONBLOCK);
    unsigned char byte;
    return fd >= 0 && read(fd, &byte, 1) >= 0;
  }
  if (!strcmp(action, "sysctl")) {
    int count = 0;
    size_t size = sizeof count;
    return sysctlbyname("hw.ncpu", &count, &size, NULL, 0) == 0 && count > 0;
  }
  if (!strcmp(action, "sink")) {
    int fd = open("/dev/null", O_WRONLY);
    return fd >= 0 && write(fd, "x", 1) == 1;
  }
  if (!strcmp(action, "write"))
    return open(value, O_WRONLY | O_CREAT | O_EXCL, 0600) >= 0;
  if (!strcmp(action, "connect")) {
    struct sockaddr_in local = {.sin_family = AF_INET,
                                .sin_addr.s_addr = htonl(INADDR_LOOPBACK),
                                .sin_port = htons(atoi(value))};
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    return fd >= 0 && connect(fd, (struct sockaddr *)&local, sizeof(local)) == 0;
  }
  if (!strcmp(action, "exec")) {
    execl("/usr/bin/true", "true", NULL);
    return 0;
  }
  if (!strcmp(action, "fork")) {
    pid_t pid = fork();
    if (!pid)
      _exit(0);
    int status;
    return pid > 0 && waitpid(pid, &status, 0) == pid && WIFEXITED(status) &&
           WEXITSTATUS(status) == 0;
  }
  return 0;
}

static int exhaust_memory(void) {
  volatile unsigned char *bytes = malloc(270 * 1024 * 1024);
  if (!bytes)
    return 6;
  for (size_t i = 0; i < 270 * 1024 * 1024; i += 4096)
    bytes[i] = 1;
  pause();
  return 7;
}

int main(int argc, char **argv) {
  int inspect = argc == 3 && !strcmp(argv[1], "inspect");
  int vm = inspect || (argc == 3 && !strcmp(argv[1], "run"));
  if (argc == 3 && !vm) {
    errno = 0;
    if (permitted(argv[1], argv[2]))
      return 0;
    // Missing fixtures, broken controls and ordinary I/O errors are not denials.
    return errno == EPERM || errno == EACCES ? 1 : 3;
  }
  if (vm && getenv("RZUI_TEST_SECRET") && fcntl(100, F_GETFD) >= 0 && isatty(101)) {
    fputs("control: environment, file and PTY visible\n", stderr);
    return 2;
  }
  if (getenv("RINZU_UI_SOCKET") || getenv("RZUI_TEST_SECRET") || getenv("HOME") ||
      getenv("RINZU_RZUI_OWNER") || fcntl(100, F_GETFD) >= 0 || fcntl(101, F_GETFD) >= 0 ||
      isatty(0) || isatty(1) || isatty(2)) {
    fputs("inherited private data\n", stderr);
    return 2;
  }
  if (!vm)
    return 2;
  FILE *source = fopen(argv[2], "r");
  if (!source)
    return 4;
  int scenario = getc(source);
  fclose(source);
  if (scenario == 'F') {
    fputs("isolated: environment, file and PTY absent\n", stderr);
    return 14;
  }
  if (scenario == 'R') {
    struct rlimit cpu, file;
    if (getrlimit(RLIMIT_CPU, &cpu) != 0 || getrlimit(RLIMIT_FSIZE, &file) != 0)
      return 13;
    fprintf(stderr, "limits %llu %llu %llu %llu\n", (unsigned long long)cpu.rlim_cur,
            (unsigned long long)cpu.rlim_max, (unsigned long long)file.rlim_cur,
            (unsigned long long)file.rlim_max);
    return 14;
  }
  if (inspect || scenario == 'W') {
    fprintf(stderr, "fixture %c %d %llu\n", scenario, getpid(),
            (unsigned long long)clock_gettime_nsec_np(CLOCK_UPTIME_RAW));
    if (scenario == 'M')
      return exhaust_memory();
    pause();
    return 5;
  }
  uint32_t ready[2] = {4, 0};
  if (write(1, ready, sizeof ready) != sizeof ready)
    return 3;
  uint32_t input[11];
  if (fread(input, 1, 8, stdin) != 8)
    return 3;
  // Conversation owners obtain the schema before opening the panel.
  // Complete that exchange so a simulated fault reaches the same first
  // drawing permit as it does with the standalone manager.
  if (input[0] == 4 && input[1] == 4) {
    static const char body[] =
        "{\"schema\":{\"parameters\":{},\"signals\":{}},\"notifications\":[]}";
    const uint32_t size = sizeof body - 1;
    const uint32_t header[] = {16 + size, 4, 1, 1, size};
    if (write(1, header, sizeof header) != sizeof header ||
        write(1, body, size) != size || fread(input, 1, 8, stdin) != 8)
      return 3;
  }
  if (input[0] != 40 || input[1] != 1 ||
      fread(input + 2, 1, sizeof input - 8, stdin) != sizeof input - 8 ||
      input[10] != 0)
    return 3;
  fprintf(stderr, "fixture %c %d\n", scenario, getpid());
  // Lower-case cases first complete one legitimate offer. A new ticket
  // must not authorize retransmission of any part of the previous reply.
  uint32_t response[] = {44, 1, 1, 1, 0, 1, 0, 0, 0, 0, 0, 0};
  if (scenario == 'J') {
    // Commit a static frame and then exceed RSS without another permit.
    uint32_t ack[4];
    if (write(1, response, sizeof response) != sizeof response ||
        fread(ack, 1, sizeof ack, stdin) != sizeof ack || ack[2] != 1 || ack[3] != 1)
      return 24;
    return exhaust_memory();
  }
  if (scenario == 'C') {
    // Burn 200 ms of CPU per permit. Let the manager pace the worker past
    // the former 120 s cap, with a final stop in case the test loses control.
    response[4] = 60;
    for (;;) {
      uint64_t start = clock_gettime_nsec_np(CLOCK_PROCESS_CPUTIME_ID);
      if (start > 122000000000ULL) {
        fputs("fixture reached its own stop\n", stderr);
        return 22;
      }
      while (clock_gettime_nsec_np(CLOCK_PROCESS_CPUTIME_ID) - start < 200000000) {
      }
      uint32_t ack[4];
      fprintf(stderr, "cpu %llu\n", (unsigned long long)(start / 1000000));
      response[1] = input[2];
      if (write(1, response, sizeof response) != sizeof response ||
          fread(ack, 1, sizeof ack, stdin) != sizeof ack || ack[2] != input[2] || ack[3] != 1 ||
          fread(input, 1, sizeof input, stdin) != sizeof input)
        return 23;
    }
  }
  if (scenario >= 'a' && scenario <= 'z') {
    response[4] = 60;
    uint32_t ack[4];
    if (write(1, response, sizeof response) != sizeof response ||
        fread(ack, 1, sizeof ack, stdin) != sizeof ack || ack[0] != 12 || ack[1] != 2 ||
        ack[2] != 1 || ack[3] != 1 || fread(input, 1, sizeof input, stdin) != sizeof input ||
        input[0] != 40 || input[1] != 1 || input[2] != 2)
      return 11;
    if (scenario != 'r')
      response[1] = input[2];
    if (scenario == 'g') {
      // Require a resize between the two replies, keeping the old generation.
      if (input[3] != 2)
        return 12;
    }
    if (scenario == 't')
      response[1] = 42;
    if (scenario == 'v')
      response[3] = 0;
    if (scenario == 'l')
      response[7] = 257;
    if (scenario == 'b')
      response[0] = 1114113;
    if (scenario == 'p')
      return write(1, response, 11) == 11 ? 0 : 13;
    if (scenario == 'c') {
      if (write(1, response, 11) != 11)
        return 17;
      usleep(200000);
      if (write(1, (char *)response + 11, sizeof response - 11) != sizeof response - 11 ||
          fread(ack, 1, sizeof ack, stdin) != sizeof ack || ack[2] != 2 || ack[3] != 3 ||
          fread(input, 1, sizeof input, stdin) != sizeof input || input[2] != 3 || input[3] != 2)
        return 18;
      response[1] = 3;
      response[2] = 2;
      response[4] = 0;
    }
    if (scenario == 'x') {
      // The caller closes the broker while a reply is in flight.
      if (write(1, response, 11) != 11)
        return 14;
      pause();
    }
    if (write(1, response, sizeof response) != sizeof response)
      return 15;
    pause();
    return 16;
  }
  if (scenario == 'I') {
    // Ignore a correctly received budget and send a 20-byte 1x1 RGBA body.
    uint32_t image[] = {56, 1, 1, 1, 0, 1, 0, 0, 0, 0, 1, 1, 1, 4, 0};
    if (input[8] != 19 || write(STDOUT_FILENO, image, sizeof image) != sizeof image)
      return 9;
    pause();
    return 10;
  }
  if (scenario == 'S') {
    raise(SIGSTOP);
    return 5;
  }
  if (scenario == 'H') {
    for (;;) {
    }
  }
  if (scenario == 'M')
    return exhaust_memory();
  if (scenario == 'N' || scenario == 'A') {
    // A packet within the channel limit must reach body validation.
    response[0] = scenario == 'N' ? 1114111 : 1114112;
    size_t size = response[0] + 4;
    char *body = calloc(1, size);
    if (!body)
      return 19;
    memcpy(body, response, sizeof response);
    for (size_t i = 0; i < size;) {
      ssize_t sent = write(1, body + i, size - i);
      if (sent <= 0)
        return 20;
      i += (size_t)sent;
    }
    pause();
    return 21;
  }
  if (scenario == 'E')
    return 8;
  if (scenario == 'K')
    response[8] = 1;
  if (scenario == 'D')
    response[9] = 129;
  if (scenario == 'T')
    response[1] = 42;
  if (scenario == 'G')
    response[2] = 2;
  if (scenario == 'V')
    response[3] = 0;
  if (scenario == 'L')
    response[7] = 257;
  if (scenario == 'B')
    response[0] = 1114113;
  size_t n = scenario == 'P' ? 11 : sizeof response;
  if (write(STDOUT_FILENO, response, n) != (ssize_t)n)
    return 9;
  if (scenario != 'P')
    pause();
  return 0;
}
