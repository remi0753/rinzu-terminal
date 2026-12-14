// Contiguous signed cells for the VM's bounded grid operations. No bytecode,
// callbacks or host handles cross this boundary.
#include "plane.h"
#include <stdlib.h>

struct rzv_plane {
  int64_t w, h, count;
  rinzu_native_byte_array_t rgba;
  int32_t data[];
};

static int fits(int64_t n) {
  return n >= INT32_MIN && n <= INT32_MAX;
}

static int same(const rzv_plane *a, const rzv_plane *b) {
  return a && b && a->w == b->w && a->h == b->h;
}

rzv_plane *rzv_create(int64_t width, int64_t height) {
  if (width < 1 || width > 8192 || height < 1 || height > 8192 || width * height > 262144)
    return NULL;
  rzv_plane *p = calloc(1, sizeof(*p) + (size_t)(width * height) * sizeof(int32_t));
  if (p) {
    p->w = width;
    p->h = height;
    p->count = width * height;
  }
  return p;
}

void rzv_destroy(rzv_plane *p) {
  if (p)
    free(p->rgba.data);
  free(p);
}

int64_t rzv_get(const rzv_plane *p, int64_t index) {
  if (!p || index < 0 || index >= p->count)
    return INT64_MAX;
  return p->data[index];
}

int64_t rzv_put(rzv_plane *p, int64_t index, int64_t value) {
  if (!p || index < 0 || index >= p->count || !fits(value))
    return 0;
  p->data[index] = (int32_t)value;
  return 1;
}

int64_t rzv_ramp(rzv_plane *p, int64_t dx, int64_t dy, int64_t base, int64_t divisor) {
  if (!p || !fits(dx) || !fits(dy) || !fits(base) || !fits(divisor) || divisor == 0)
    return 0;
  for (int64_t y = 0; y < p->h; ++y)
    for (int64_t x = 0; x < p->w; ++x) {
      int64_t value = (base + x * dx + y * dy) / divisor;
      if (!fits(value))
        return 0;
      p->data[y * p->w + x] = (int32_t)value;
    }
  return 1;
}

int64_t rzv_stencil(rzv_plane *out, const rzv_plane *src, const rzv_plane *bias, int64_t weight,
                    int64_t divisor) {
  if (!same(out, src) || !same(out, bias) || out == src || out == bias || !fits(weight) ||
      !fits(divisor) || divisor == 0)
    return 0;
  const int64_t w = out->w;
  const int32_t *p = src->data;
  for (int64_t i = 0; i < out->count; ++i) {
    int64_t value = 0;
    if (i >= w && i < out->count - w && i % w && i % w != w - 1) {
      // Promote before the first sum, including for negative coefficients.
      value = (weight * p[i] + p[i - 1] + p[i + 1] + p[i - w] + p[i + w] + bias->data[i]) / divisor;
      if (!fits(value))
        return 0;
    }
    out->data[i] = (int32_t)value;
  }
  return 1;
}

static int64_t clip(int64_t n, int64_t max) {
  return n < 0 ? 0 : n > max ? max : n;
}

int64_t rzv_warp(rzv_plane *out, const rzv_plane *src, const rzv_plane *u, const rzv_plane *v,
                 int64_t unit, int64_t gain) {
  if (!same(out, src) || !same(u, v) || out == src || out == u || out == v || out->w % u->w ||
      out->h % u->h || unit < 1 || unit > 8192 || gain < 0 || gain > 256)
    return 0;
  const int64_t w = out->w, h = out->h, sx = w / u->w, sy = h / u->h;
  const int32_t *p = src->data;
  for (int64_t y = 0; y < h; ++y)
    for (int64_t x = 0; x < w; ++x) {
      const int64_t flow = y / sy * u->w + x / sx;
      const int64_t bx = clip(x * unit - u->data[flow], (w - 1) * unit);
      const int64_t by = clip(y * unit - v->data[flow], (h - 1) * unit);
      const int64_t a = bx / unit, b = by / unit, c = clip(a + 1, w - 1), d = clip(b + 1, h - 1);
      const int64_t fx = bx % unit, fy = by % unit;
      // Weights are non-negative and sum to unit^2. Intermediates fit
      // in 58 signed bits for every allowed i32 sample. Truncate twice.
      const int64_t upper = p[b * w + a] * (unit - fx) + p[b * w + c] * fx;
      const int64_t lower = p[d * w + a] * (unit - fx) + p[d * w + c] * fx;
      const int64_t sample = (upper * (unit - fy) + lower * fy) / (unit * unit);
      out->data[y * w + x] = (int32_t)(sample * gain / 256);
    }
  return 1;
}

// One bounded scratch image per source plane. Rinzu copies this synchronous
// result before the next call, so subsequent writes cannot change a frame.
const rinzu_native_byte_array_t *rzv_colors(rzv_plane *indices, const rzv_plane *second,
                                            const rzv_plane *a, const rzv_plane *b, int64_t base) {
  if (!same(indices, second) || !a || !b || base < 0 || base > 0xffffff)
    return NULL;
  rinzu_native_byte_array_t *image = &indices->rgba;
  if (!image->data) {
    image->length = (size_t)indices->count * 4;
    image->data = malloc(image->length);
    if (!image->data)
      return NULL;
  }
  for (int64_t i = 0; i < indices->count; ++i) {
    const int64_t left = indices->data[i], right = second->data[i];
    if (left < 0 || left >= a->count || right < 0 || right >= b->count)
      return NULL;
    const int64_t rgb = base + a->data[left] + b->data[right];
    if (rgb < 0 || rgb > 0xffffff)
      return NULL;
    uint8_t *rgba = image->data + 4 * i;
    rgba[0] = (uint8_t)(rgb >> 16);
    rgba[1] = (uint8_t)(rgb >> 8);
    rgba[2] = (uint8_t)rgb;
    rgba[3] = 255;
  }
  return image;
}

int64_t rzv_distances(rzv_plane *out, const rzv_plane *xs, const rzv_plane *ys, int64_t count) {
  if (!out || !xs || !ys || out == xs || out == ys || out->w != out->h || count < 0 ||
      count > out->w || count > xs->count || count > ys->count)
    return 0;
  for (int64_t i = 0; i < out->h; i++)
    for (int64_t j = 0; j < out->w; j++) {
      int64_t result = 0;
      if (i < count && j < count) {
        const int64_t x = (int64_t)xs->data[j] - xs->data[i],
                      y = (int64_t)ys->data[j] - ys->data[i];
        if (x < -46340 || x > 46340 || y < -46340 || y > 46340)
          return 0;
        result = x * x + y * y;
        if (!fits(result))
          return 0;
      }
      out->data[i * out->w + j] = (int32_t)result;
    }
  return 1;
}

int64_t rzv_counts(rzv_plane *out, const rzv_plane *matrix, int64_t low, int64_t high) {
  if (!out || !matrix || out == matrix || out->count != matrix->h || low > high)
    return 0;
  for (int64_t i = 0; i < matrix->h; i++) {
    int32_t count = 0;
    for (int64_t j = 0; j < matrix->w; j++) {
      const int32_t value = matrix->data[i * matrix->w + j];
      count += value >= low && value < high;
    }
    out->data[i] = count;
  }
  return 1;
}

int64_t rzv_deltas(rzv_plane *out, const rzv_plane *matrix, const rzv_plane *src, int64_t low,
                   int64_t high, int64_t factor, int64_t bias, int64_t scale) {
  if (!out || !matrix || !src || out == matrix || out == src || out->count != matrix->h ||
      matrix->w != matrix->h || out->count != src->count || low > high || !fits(factor) ||
      !fits(bias) || !fits(scale))
    return 0;
  for (int64_t i = 0; i < matrix->h; i++) {
    int64_t sum = 0;
    for (int64_t j = 0; j < matrix->w; j++) {
      const int64_t value = matrix->data[i * matrix->w + j];
      if (value >= low && value < high) {
        const int64_t divisor = bias + scale * value;
        if (!divisor)
          return 0;
        // The product fits i64 with room for the checked i32 sum.
        const int64_t delta = (int64_t)src->data[j] - src->data[i];
        sum += delta * factor / divisor;
        if (!fits(sum))
          return 0;
      }
    }
    out->data[i] = (int32_t)sum;
  }
  return 1;
}
