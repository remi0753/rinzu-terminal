#pragma once
#include <stdint.h>

typedef struct rzv_plane rzv_plane;

rzv_plane *rzv_create(int64_t width, int64_t height);
void rzv_destroy(rzv_plane *p);
int64_t rzv_get(const rzv_plane *p, int64_t index);
int64_t rzv_put(rzv_plane *p, int64_t index, int64_t value);
int64_t rzv_ramp(rzv_plane *p, int64_t dx, int64_t dy, int64_t base, int64_t divisor);
int64_t rzv_stencil(rzv_plane *out, const rzv_plane *src, const rzv_plane *bias, int64_t weight,
                    int64_t divisor);
int64_t rzv_warp(rzv_plane *out, const rzv_plane *src, const rzv_plane *u, const rzv_plane *v,
                 int64_t unit, int64_t gain);
#include <rinzu/native_bytes.h>
const rinzu_native_byte_array_t *rzv_colors(rzv_plane *indices, const rzv_plane *second,
                                            const rzv_plane *a, const rzv_plane *b, int64_t base);
int64_t rzv_distances(rzv_plane *out, const rzv_plane *xs, const rzv_plane *ys, int64_t count);
int64_t rzv_counts(rzv_plane *out, const rzv_plane *matrix, int64_t low, int64_t high);
int64_t rzv_deltas(rzv_plane *out, const rzv_plane *matrix, const rzv_plane *src, int64_t low,
                   int64_t high, int64_t factor, int64_t bias, int64_t scale);
