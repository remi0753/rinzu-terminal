#ifndef RINZU_TERMINAL_CELL_MASK_H
#define RINZU_TERMINAL_CELL_MASK_H
#include "rinzu/native_bytes.h"
#include <stdint.h>

typedef struct RinzuTerminalCellMask RinzuTerminalCellMask;
RinzuTerminalCellMask *rinzu_terminal_cell_mask_create(int64_t scalar,
                                                       int64_t width,
                                                       int64_t height,
                                                       int64_t thickness);
int64_t rinzu_terminal_cell_mask_size(RinzuTerminalCellMask *mask);
const rinzu_native_byte_array_t *
rinzu_terminal_cell_mask_bytes(RinzuTerminalCellMask *mask);
void rinzu_terminal_cell_mask_destroy(RinzuTerminalCellMask *mask);
int64_t rinzu_terminal_cell_mask_live_bytes(void);
#endif
