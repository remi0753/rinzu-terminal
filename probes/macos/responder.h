#ifndef RINZU_TERMINAL_PHASE0_RESPONDER_H
#define RINZU_TERMINAL_PHASE0_RESPONDER_H
#include <stdint.h>

/* Inject into this application's focused surface on Main. Returns 1 if the
   surface implements the text input client, 0 if absent, <0 on failure. */
int64_t rinzu_terminal_probe_keys(void);

#endif
