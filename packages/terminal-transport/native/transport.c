#define _POSIX_C_SOURCE 200809L
#include "transport.h"

#include <errno.h>
#include <pthread.h>
#include <rinzu/native_completion.h>
#include <stdlib.h>
#include <time.h>

enum { SLOTS = 4, READ_MAX = 65536 };

struct Read {
  rinzu_native_completion_v2_t completion;
  rinzu_native_byte_array_t bytes;
  bool inverted;
  uint8_t data[READ_MAX];
};

struct Queue {
  pthread_mutex_t mutex;
  pthread_cond_t available;
  pthread_t producer;
  unsigned head, pending, next, work;
  bool stopping, wait_for_wake;
  struct Read slots[SLOTS];
};

static _Atomic int64_t live_queues, live_workers, pending_reads,
    registered_wakes;

static void publish(struct Read *read, bool wait_for_wake) {
  if (wait_for_wake) {
    /* In the correctness probe give the consumer a bounded opportunity to
       register. The timed benchmark disables this test gate. */
    const struct timespec pause = {.tv_nsec = 200000};
    for (unsigned attempt = 0; attempt < 500; ++attempt) {
      if (atomic_load_explicit(&read->completion.notification,
                               memory_order_acquire))
        break;
      nanosleep(&pause, NULL);
    }
  }
  rinzu_native_completion_wake_t *wake =
      rinzu_native_completion_v2_publish_target(&read->completion);
  // Publication is the last access to the slot by this producer.
  if (wake) {
    atomic_fetch_add(&registered_wakes, 1);
    wake->notify(wake);
    wake->release(wake);
  }
}

static void *produce(void *opaque) {
  struct Queue *queue = opaque;
  atomic_fetch_add(&live_workers, 1);
  pthread_mutex_lock(&queue->mutex);
  for (;;) {
    while (!queue->work && !queue->stopping)
      pthread_cond_wait(&queue->available, &queue->mutex);
    if (!queue->work)
      break;
    struct Read *read = &queue->slots[queue->next];
    queue->next = (queue->next + 1) % SLOTS;
    --queue->work;
    bool discard = queue->stopping;
    pthread_mutex_unlock(&queue->mutex);
    if (discard) {
      read->bytes.length = 0;
    } else {
      const uint8_t pattern[] = {0, 255, 128, 27};
      uint8_t mask = read->inverted ? 255 : 0;
      for (size_t index = 0; index < read->bytes.length; ++index)
        read->data[index] = pattern[index % sizeof(pattern)] ^ mask;
    }
    publish(read, queue->wait_for_wake);
    pthread_mutex_lock(&queue->mutex);
  }
  pthread_mutex_unlock(&queue->mutex);
  atomic_fetch_sub(&live_workers, 1);
  return NULL;
}

void *rinzu_terminal_queue_open(bool wait_for_wake) {
  struct Queue *queue = calloc(1, sizeof(*queue));
  if (!queue)
    return NULL;
  queue->wait_for_wake = wait_for_wake;
  if (pthread_mutex_init(&queue->mutex, NULL)) {
    free(queue);
    return NULL;
  }
  if (pthread_cond_init(&queue->available, NULL)) {
    pthread_mutex_destroy(&queue->mutex);
    free(queue);
    return NULL;
  }
  if (pthread_create(&queue->producer, NULL, produce, queue)) {
    pthread_cond_destroy(&queue->available);
    pthread_mutex_destroy(&queue->mutex);
    free(queue);
    return NULL;
  }
  atomic_fetch_add(&live_queues, 1);
  return queue;
}

int32_t rinzu_terminal_queue_submit(void *opaque, int64_t length,
                                    bool inverted) {
  struct Queue *queue = opaque;
  if (length < 0 || length > READ_MAX || queue->stopping)
    return -EINVAL;
  if (queue->pending == SLOTS)
    return 0;
  pthread_mutex_lock(&queue->mutex);
  struct Read *slot = &queue->slots[(queue->head + queue->pending) % SLOTS];
  rinzu_native_completion_v2_init(&slot->completion);
  slot->bytes =
      (rinzu_native_byte_array_t){.data = slot->data, .length = (size_t)length};
  slot->inverted = inverted;
  ++queue->pending;
  ++queue->work;
  atomic_fetch_add(&pending_reads, 1);
  pthread_cond_signal(&queue->available);
  pthread_mutex_unlock(&queue->mutex);
  return 1;
}

static struct Read *front(struct Queue *queue) {
  return queue->pending ? &queue->slots[queue->head] : NULL;
}

void *rinzu_terminal_queue_completion(void *opaque) {
  struct Read *read = front(opaque);
  return read ? &read->completion.base : NULL;
}

const rinzu_native_byte_array_t *rinzu_terminal_queue_bytes(void *opaque) {
  struct Read *read = front(opaque);
  return read && rinzu_native_completion_is_done(&read->completion.base)
             ? &read->bytes
             : NULL;
}

int32_t rinzu_terminal_queue_ack(void *opaque) {
  struct Queue *queue = opaque;
  struct Read *read = front(queue);
  if (!read || !rinzu_native_completion_is_done(&read->completion.base))
    return -EBUSY;
  queue->head = (queue->head + 1) % SLOTS;
  --queue->pending;
  atomic_fetch_sub(&pending_reads, 1);
  return 0;
}

void rinzu_terminal_queue_stop(void *opaque) {
  struct Queue *queue = opaque;
  pthread_mutex_lock(&queue->mutex);
  queue->stopping = true;
  pthread_cond_signal(&queue->available);
  pthread_mutex_unlock(&queue->mutex);
}

int32_t rinzu_terminal_queue_destroy(void *opaque) {
  struct Queue *queue = opaque;
  if (!queue->stopping || queue->pending)
    return -EBUSY;
  int status = pthread_join(queue->producer, NULL);
  if (status)
    return -status;
  pthread_cond_destroy(&queue->available);
  pthread_mutex_destroy(&queue->mutex);
  atomic_fetch_sub(&live_queues, 1);
  free(queue);
  return 0;
}

int64_t rinzu_terminal_queue_live(void) { return atomic_load(&live_queues); }
int64_t rinzu_terminal_queue_workers(void) {
  return atomic_load(&live_workers);
}
int64_t rinzu_terminal_queue_pending(void) {
  return atomic_load(&pending_reads);
}
int64_t rinzu_terminal_queue_wakes(void) {
  return atomic_load(&registered_wakes);
}

int64_t rinzu_terminal_monotonic_nanos(void) {
  struct timespec value;
  if (clock_gettime(CLOCK_MONOTONIC, &value))
    return -errno;
  return (int64_t)value.tv_sec * INT64_C(1000000000) + value.tv_nsec;
}
