#ifndef RZUI_JOB_H
#define RZUI_JOB_H
#include <rinzu/native_bytes.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>

int32_t rz_job_init(void);
const rinzu_native_byte_array_t *rz_job_executable(void);
int32_t rz_job_run(const uint8_t *arguments, size_t length, const char *cwd,
                   const char *diagnostics);
int32_t rz_job_status(void);
int32_t rz_job_interrupted(void);
void *rz_job_wait_input(int64_t timeout_ms);
struct RzJobUsage {
  int64_t residentBytes;
  int64_t cpuNs;
};
bool rz_job_usage(struct RzJobUsage *out);
void *rz_job_wait(int32_t child, int64_t timeout_ms);
int32_t rz_job_remove(const char *directory);
int64_t rz_job_time(void);
int32_t rz_channel_fd(void);
int32_t rz_channel_write(const uint8_t *data, size_t length);
int32_t rz_channel_read(void);
const rinzu_native_byte_array_t *rz_channel_bytes(void);
void rz_channel_close(void);
const rinzu_native_byte_array_t *rz_job_path(const char *path);
#endif
