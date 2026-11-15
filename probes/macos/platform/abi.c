#include "abi.h"

int64_t rinzu_terminal_abi_value(int64_t value) { return value + 1; }

int64_t rinzu_terminal_abi_apply(int64_t value, int64_t (*callback)(int64_t)) {
  return callback(value);
}

#ifdef RINZU_C_PROBE
#include <stdio.h>

static int64_t add_ten(int64_t value) { return value + 10; }

int main(void) {
  if (rinzu_terminal_abi_apply(rinzu_terminal_abi_value(31), add_ten) != 42)
    return 1;
  puts("C caller/callback: 42");
  return 0;
}
#endif
