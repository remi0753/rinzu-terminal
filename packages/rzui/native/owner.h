#ifndef RZUI_OWNER_H
#define RZUI_OWNER_H
#include <rinzu/native_bytes.h>
#include <stddef.h>
#include <stdint.h>
#include <unistd.h>

int32_t rz_owner_bind(const char *address, const char *path);
int32_t rz_owner_spawn(const uint8_t *arguments, size_t bytes,
                       const char *address, int32_t detached);
int32_t rz_owner_live(int32_t agent);
int32_t rz_owner_accept(int32_t listener);
int64_t rz_owner_peer(int32_t fd, int32_t agent);
int32_t rz_owner_same(int32_t first, int32_t second);
int32_t rz_keep_foreground(void);
int32_t rz_keep_connect(int32_t fd, int32_t show, int32_t application);
int32_t rz_keep_inherited(int32_t group);
int32_t rz_keep_accept(void);
int32_t rz_owner_connect(const char *address);
int32_t rz_owner_read(int32_t fd);
const rinzu_native_byte_array_t *rz_owner_chunk(void);
int32_t rz_owner_write(int32_t fd, const uint8_t *data, size_t length,
                       int32_t timeout);
int32_t rz_owner_send(int32_t fd, const uint8_t *data, size_t length,
                      int32_t timeout);
#endif
