#ifndef RINZU_TERMINAL_TRANSPORT_H
#define RINZU_TERMINAL_TRANSPORT_H
#include <rinzu/native_bytes.h>
#include <stdbool.h>
#include <stdint.h>

/* One Owner controls each queue. Only the producer touches in-flight payloads.
 */
void *rinzu_terminal_queue_open(bool wait_for_wake);
int32_t rinzu_terminal_queue_submit(void *queue, int64_t length, bool inverted);
void *rinzu_terminal_queue_completion(void *queue);
const rinzu_native_byte_array_t *rinzu_terminal_queue_bytes(void *queue);
int32_t rinzu_terminal_queue_ack(void *queue);
void rinzu_terminal_queue_stop(void *queue);
int32_t rinzu_terminal_queue_destroy(void *queue);

int64_t rinzu_terminal_queue_live(void);
int64_t rinzu_terminal_queue_workers(void);
int64_t rinzu_terminal_queue_pending(void);
int64_t rinzu_terminal_queue_wakes(void);
int64_t rinzu_terminal_monotonic_nanos(void);

#endif
