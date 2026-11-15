#ifndef RINZU_TERMINAL_PROBE_ABI_H
#define RINZU_TERMINAL_PROBE_ABI_H

#include <stdint.h>

int64_t rinzu_terminal_abi_value(int64_t value);
int64_t rinzu_terminal_abi_apply(int64_t value, int64_t (*callback)(int64_t));

#endif
