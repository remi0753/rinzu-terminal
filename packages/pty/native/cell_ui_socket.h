#ifndef RINZU_TERMINAL_CELL_UI_SOCKET_H
#define RINZU_TERMINAL_CELL_UI_SOCKET_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

int rzui_prepare_descriptor(int fd, bool writing);
int rzui_socket_open(void);
int rzui_socket_connect(int fd, const uint8_t *path, size_t length);
int rzui_socket_receive_pipes(int fd, int pipes[2]);

// The terminal and the client derive the same locations from Darwin process
// identities. The addresses are never authority to use a pane.
int rzui_listener_directory(char *path, size_t size, bool query);
int rzui_discover_connection(bool query);
const char *rzui_discover_attach(void);

#endif
