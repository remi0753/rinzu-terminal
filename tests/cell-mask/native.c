#include "../../packages/cell-mask/native/mask.h"
#include <assert.h>
#include <limits.h>
#include <pthread.h>
#include <stdio.h>

static void *repeat(void *unused) {
  (void)unused;
  for (int i = 0; i < 200; ++i) {
    RinzuTerminalCellMask *mask =
        rinzu_terminal_cell_mask_create(0x256d + i % 4, 7, 15, 1);
    assert(mask && rinzu_terminal_cell_mask_size(mask) == 105);
    const rinzu_native_byte_array_t *bytes =
        rinzu_terminal_cell_mask_bytes(mask);
    assert(bytes && bytes->length == 105);
    rinzu_terminal_cell_mask_destroy(mask);
  }
  return NULL;
}
int main(void) {
  const int geometries[][3] = {{1, 1, 1},   {7, 15, 1},  {14, 30, 2},
                               {8, 16, 1},  {16, 32, 2}, {9, 17, 1},
                               {18, 34, 2}, {8, 16, 3}};
  for (size_t g = 0; g < sizeof(geometries) / sizeof(geometries[0]); ++g) {
    int accepted = 0;
    for (int scalar = 0; scalar <= 0xe0d4; ++scalar) {
      RinzuTerminalCellMask *mask = rinzu_terminal_cell_mask_create(
          scalar, geometries[g][0], geometries[g][1], geometries[g][2]);
      if (!mask)
        continue;
      assert(rinzu_terminal_cell_mask_size(mask) ==
             geometries[g][0] * geometries[g][1]);
      rinzu_terminal_cell_mask_destroy(mask);
      ++accepted;
    }
    assert(accepted == 434 && !rinzu_terminal_cell_mask_live_bytes());
  }
  assert(!rinzu_terminal_cell_mask_create(-1, 7, 15, 1));
  assert(!rinzu_terminal_cell_mask_create(0xe0c0, 7, 15, 1));
  assert(!rinzu_terminal_cell_mask_create(0x2588, 0, 15, 1));
  assert(!rinzu_terminal_cell_mask_create(0x2588, 4097, 15, 1));
  assert(!rinzu_terminal_cell_mask_create(0x2588, INT64_MAX, INT64_MAX, 1));
  assert(!rinzu_terminal_cell_mask_create(0x2588, 7, 15, 8));
  assert(!rinzu_terminal_cell_mask_create(0x2588, 7, 15, 0));
  assert(rinzu_terminal_cell_mask_size(NULL) == -1);
  assert(!rinzu_terminal_cell_mask_bytes(NULL));
  rinzu_terminal_cell_mask_destroy(NULL);
  RinzuTerminalCellMask *full =
      rinzu_terminal_cell_mask_create(0x2588, 4096, 4096, 1);
  assert(full && rinzu_terminal_cell_mask_size(full) == 16777216);
  const rinzu_native_byte_array_t *bytes = rinzu_terminal_cell_mask_bytes(full);
  assert(rinzu_terminal_cell_mask_live_bytes() == 16777216);
  for (size_t i = 0; i < bytes->length; ++i)
    assert(bytes->data[i] == 255);
  rinzu_terminal_cell_mask_destroy(full);
  pthread_t workers[4];
  for (int i = 0; i < 4; ++i)
    assert(!pthread_create(&workers[i], NULL, repeat, NULL));
  for (int i = 0; i < 4; ++i)
    assert(!pthread_join(workers[i], NULL));
  assert(!rinzu_terminal_cell_mask_live_bytes());
  puts("CELL-MASK:bounds:maximum:parallel:retired:corpus");
}
