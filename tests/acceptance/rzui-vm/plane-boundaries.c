#include "plane.h"
#include <assert.h>
#include <limits.h>
#include <stddef.h>

#ifdef NDEBUG
#error These tests require assertions
#endif

// Run this probe with address and undefined-behavior sanitizers.
int main(void) {
  rzv_plane *largest = rzv_create(512, 512);
  assert(largest && rzv_put(largest, 262143, INT32_MAX));
  assert(rzv_get(largest, 262143) == INT32_MAX && !rzv_put(largest, 262144, 1));
  rzv_destroy(largest);
  assert(!rzv_create(0, 1) && !rzv_create(INT64_MAX, 1) && !rzv_create(513, 512));
  assert(!rzv_ramp(NULL, 0, 0, 0, 1));
  for (int w = 1; w <= 20; w++)
    for (int h = 1; h <= 16; h++) {
      int n = w * h;
      rzv_plane *x = rzv_create(w, h), *y = rzv_create(w, h), *out = rzv_create(w, h),
                *u = rzv_create(1, 1), *v = rzv_create(1, 1);
      assert(x && y && out && u && v);
      assert(!rzv_put(x, -1, 1) && !rzv_put(x, n, 0) && !rzv_put(x, 0, INT64_MIN) &&
             rzv_get(x, n) == INT64_MAX);
      assert(!rzv_ramp(x, 0, 0, INT32_MIN, -1));
      assert(rzv_ramp(x, 1, w, 0, 1));
      assert(!rzv_warp(x, x, u, v, 1, 2) && !rzv_stencil(x, x, y, 1, 1));
      assert(rzv_warp(out, x, u, v, 1, 256));
      for (int i = 0; i < n; i++)
        assert(rzv_get(out, i) == i);
      assert(rzv_put(u, 0, INT32_MIN) && rzv_put(v, 0, INT32_MAX));
      assert(rzv_warp(out, x, u, v, 8192, 256));
      for (int i = 0; i < n; i++)
        assert(rzv_get(out, i) == w - 1);
      assert(rzv_ramp(x, 0, 0, INT32_MIN, 1));
      assert(rzv_warp(out, x, u, v, 8192, 256));
      assert(rzv_get(out, 0) == INT32_MIN);
      assert(rzv_stencil(out, x, y, INT32_MAX, 1) == (w < 3 || h < 3));
      assert(!rzv_colors(x, y, x, y, 0));
      assert(rzv_ramp(x, 0, 0, 0, 1));
      const rinzu_native_byte_array_t *image = rzv_colors(x, y, x, y, 0x112233);
      assert(image && image->length == (size_t)4 * n && image->data[4 * n - 1] == 255 &&
             image->data[4 * n - 2] == 0x33);
      // Reuse the backing image. A later invalid lookup must not publish it.
      assert(rzv_colors(x, y, x, y, 0) == image && image->data[4 * n - 2] == 0);
      assert(rzv_put(x, n - 1, n) && !rzv_colors(x, y, x, y, 0));
      rzv_destroy(x);
      rzv_destroy(y);
      rzv_destroy(out);
      rzv_destroy(u);
      rzv_destroy(v);
    }
  rzv_plane *x = rzv_create(2, 1), *out = rzv_create(2, 1), *m = rzv_create(2, 2);
  assert(rzv_put(x, 0, INT32_MIN) && rzv_put(x, 1, INT32_MAX));
  assert(!rzv_distances(m, x, x, 2));
  assert(!rzv_deltas(out, m, x, 0, 1, INT32_MIN, -1, 0));
  assert(!rzv_deltas(out, m, x, 0, 1, INT32_MAX, 0, 0));
  assert(!rzv_counts(x, m, 2, 1));
  assert(rzv_put(x, 0, 0) && rzv_put(x, 1, 2));
  // Both coordinates change by two. The squared distance is eight.
  assert(rzv_distances(m, x, x, 2) && rzv_get(m, 1) == 8);
  assert(rzv_counts(out, m, 1, 8) && rzv_get(out, 0) == 0);
  assert(rzv_counts(out, m, 1, 9));
  assert(rzv_get(out, 0) == 1 && rzv_get(out, 1) == 1);
  assert(rzv_deltas(out, m, x, 1, 9, 8, 0, 1));
  assert(rzv_get(out, 0) == 2 && rzv_get(out, 1) == -2);
  rzv_destroy(x);
  rzv_destroy(out);
  rzv_destroy(m);
}
