// This executable only runs in the private test directory. Probe the OS
// policies independently of the script parser, then emulate a broken sender.
#include <arpa/inet.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

static int permitted(const char *action, const char *value) {
  if (!strcmp(action, "read"))
    return open(value, O_RDONLY) >= 0;
  if (!strcmp(action, "write"))
    return open(value, O_WRONLY | O_CREAT | O_EXCL, 0600) >= 0;
  if (!strcmp(action, "connect")) {
    struct sockaddr_in local = {.sin_family = AF_INET,
                                .sin_addr.s_addr = htonl(INADDR_LOOPBACK),
                                .sin_port = htons(atoi(value))};
    return connect(socket(AF_INET, SOCK_STREAM, 0), (struct sockaddr *)&local,
                   sizeof(local)) == 0;
  }
  if (!strcmp(action, "exec")) {
    execl("/usr/bin/true", "true", NULL);
    return 0;
  }
  if (!strcmp(action, "fork")) {
    pid_t pid = fork();
    if (!pid)
      _exit(0);
    return pid > 0;
  }
  return 0;
}

int main(int argc, char **argv) {
  if (argc == 3)
    return permitted(argv[1], argv[2]) ? 0 : 1;
  if (getenv("RINZU_UI_SOCKET") || getenv("RZUI_TEST_SECRET") ||
      getenv("HOME") || fcntl(100, F_GETFD) >= 0 || isatty(0) || isatty(1) ||
      isatty(2)) {
    fputs("inherited private data\n", stderr);
    return 2;
  }
  uint32_t ready[2] = {4, 0};
  if (write(1, ready, sizeof ready) != sizeof ready)
    return 3;
  uint32_t input[11];
  if (fread(input, 1, sizeof input, stdin) != sizeof input || input[0] != 40 ||
      input[1] != 1 || input[10] != 0)
    return 3;
  char path[4096];
  snprintf(path, sizeof path, "%s.resources/case", argv[0]);
  FILE *file = fopen(path, "r");
  if (!file)
    return 4;
  int scenario = getc(file);
  fclose(file);
  fprintf(stderr, "fixture %c %d\n", scenario, getpid());
  if (scenario == 'I') {
    // Ignore a correctly received budget and send a 20-byte 1x1 RGBA body.
    uint32_t image[] = {56, 1, 1, 1, 0, 1, 0, 0, 0, 0, 1, 1, 1, 4, 0};
    if (input[8] != 19 ||
        write(STDOUT_FILENO, image, sizeof image) != sizeof image)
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
  if (scenario == 'M') {
    volatile unsigned char *bytes = malloc(270 * 1024 * 1024);
    if (!bytes)
      return 6;
    for (size_t i = 0; i < 270 * 1024 * 1024; i += 4096)
      bytes[i] = 1;
    pause();
    return 7;
  }
  if (scenario == 'E')
    return 8;
  // Length, ticket, generation, revision, fps, seconds, nanos,
  // target count, selection revision and length, content kind and run count.
  uint32_t response[] = {44, 1, 1, 1, 0, 1, 0, 0, 0, 0, 0, 0};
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
