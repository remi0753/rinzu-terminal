#ifndef RINZU_TERMINAL_CELL_UI_H
#define RINZU_TERMINAL_CELL_UI_H

#include <rinzu/native_bytes.h>
#include <stdbool.h>
#include <stdint.h>

struct RzCellUiPeer {
  int64_t pid, session, group, tty, birth, micros;
};

struct RzCellUiPipes {
  int64_t readFd, writeFd;
};

struct RzCellUiManager {
  int64_t pid, channel;
};

bool rinzu_cell_ui_reserved(void *manager, int32_t channel);
bool rinzu_cell_ui_forward(void *manager, int32_t channel, int32_t fd);
bool rinzu_cell_ui_child(int32_t fd, int32_t child);
void *rinzu_cell_ui_manager(const char *tool, const char *path, int64_t sid,
                            int64_t group, const char *sample,
                            struct RzCellUiManager *out);
bool rinzu_cell_ui_reap(void *manager, bool stop);
void *rinzu_cell_ui_listen(void);
void *rinzu_cell_ui_query(void);
bool rinzu_cell_ui_guard(void *listener, void *query);
bool rinzu_cell_ui_query_live(int64_t pid, int64_t birth, int64_t micros,
                              int64_t session, int64_t group, int64_t tty);
const rinzu_native_byte_array_t *rinzu_cell_ui_path(void *listener);
void rinzu_cell_ui_unlisten(void *listener);
int32_t rinzu_cell_ui_accept(void *listener);
bool rinzu_cell_ui_peer(int32_t fd, struct RzCellUiPeer *out);
bool rinzu_cell_ui_application(int32_t fd, const char *path, struct RzCellUiPeer *out);
bool rinzu_cell_ui_peer_live(int64_t pid, int64_t birth, int64_t micros,
                             int64_t session, int64_t group, int64_t tty);
int32_t rinzu_cell_ui_handoff(int32_t fd, struct RzCellUiPipes *out);
int32_t rinzu_cell_ui_connect(const uint8_t *path, size_t length);
int32_t rinzu_cell_ui_receive_pipes(int32_t fd, struct RzCellUiPipes *out);
int32_t rinzu_cell_ui_read(int32_t fd, int32_t maximum);
const rinzu_native_byte_array_t *rinzu_cell_ui_bytes(void);
int32_t rinzu_cell_ui_write(int32_t fd, const uint8_t *bytes, size_t length,
                            int32_t offset);
void rinzu_cell_ui_close(int32_t fd);
int64_t rinzu_cell_ui_uptime_ns(void);
int32_t rinzu_cell_ui_listener_fd(void *listener);
void *rinzu_cell_ui_watch_read(int32_t fd);
void *rinzu_cell_ui_begin_read_wait(void *watch, int64_t millis);
void rinzu_cell_ui_end_read_wait(void *watch);
void rinzu_cell_ui_unwatch_read(void *watch);

#endif
