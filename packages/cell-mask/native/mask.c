// Terminal-owned cell geometry. The macOS SDK supplies only generic textures.
#include "mask.h"
#include <math.h>
#include <stdatomic.h>
#include <stdlib.h>

#pragma STDC FP_CONTRACT OFF

struct RinzuTerminalCellMask {
  rinzu_native_byte_array_t bytes;
  int width, height, thickness;
  uint8_t coverage[];
};
typedef struct {
  double x, y;
} Point;
static _Atomic int64_t live_bytes;
static int lo(int a, int b) { return a < b ? a : b; }
static int hi(int a, int b) { return a > b ? a : b; }
static int clamp(int x, int a, int b) { return lo(hi(x, a), b); }
static double low(double a, double b) { return a < b ? a : b; }
static double high(double a, double b) { return a > b ? a : b; }
static double unit(double x) { return low(high(x, 0), 1); }
static int fraction(int numerator, int denominator, int extent) {
  return (numerator * extent * 2 + denominator) / (denominator * 2);
}
static void cover(RinzuTerminalCellMask *c, int x, int y, int alpha) {
  size_t i = (size_t)y * c->width + x;
  if (alpha > c->coverage[i])
    c->coverage[i] = (uint8_t)alpha;
}
static void rect(RinzuTerminalCellMask *c, int left, int top, int right,
                 int bottom, int alpha) {
  left = clamp(left, 0, c->width);
  right = clamp(right, 0, c->width);
  top = clamp(top, 0, c->height);
  bottom = clamp(bottom, 0, c->height);
  for (int y = top; y < bottom; ++y)
    for (int x = left; x < right; ++x)
      cover(c, x, y, alpha);
}
static void line(RinzuTerminalCellMask *c, double x0, double y0, double x1,
                 double y1, double thickness) {
  double radius = thickness / 2, vx = x1 - x0, vy = y1 - y0;
  double squared = vx * vx + vy * vy;
  int left = hi(0, (int)floor(low(x0, x1) - radius - 1));
  int right = lo(c->width, (int)ceil(high(x0, x1) + radius + 1));
  int top = hi(0, (int)floor(low(y0, y1) - radius - 1));
  int bottom = lo(c->height, (int)ceil(high(y0, y1) + radius + 1));
  for (int y = top; y < bottom; ++y)
    for (int x = left; x < right; ++x) {
      double px = x + 0.5, py = y + 0.5;
      double t =
          squared == 0 ? 0 : unit(((px - x0) * vx + (py - y0) * vy) / squared);
      double dx = px - (x0 + t * vx), dy = py - (y0 + t * vy);
      int alpha = clamp(
          (int)round((radius + 0.5 - sqrt(dx * dx + dy * dy)) * 255), 0, 255);
      if (alpha)
        cover(c, x, y, alpha);
    }
}
static void polyline(RinzuTerminalCellMask *c, const Point *p, int count) {
  for (int i = 1; i < count; ++i)
    line(c, p[i - 1].x, p[i - 1].y, p[i].x, p[i].y, c->thickness);
}
static int compare(const void *a, const void *b) {
  double x = *(const double *)a, y = *(const double *)b;
  return (x > y) - (x < y);
}
static void polygon(RinzuTerminalCellMask *c, const Point *p, int count) {
  for (int y = 0; y < c->height; ++y) {
    double sample = y + 0.5, cuts[264];
    int n = 0;
    for (int i = 0; i < count; ++i) {
      Point a = p[i], b = p[(i + 1) % count];
      if ((a.y <= sample && sample < b.y) || (b.y <= sample && sample < a.y)) {
        double t = (sample - a.y) / (b.y - a.y);
        cuts[n++] = a.x + t * (b.x - a.x);
      }
    }
    qsort(cuts, (size_t)n, sizeof(double), compare);
    for (int i = 1; i < n; i += 2) {
      double left = cuts[i - 1], right = cuts[i];
      for (int x = hi(0, (int)floor(left)); x < lo(c->width, (int)ceil(right));
           ++x) {
        int alpha = (int)round(unit(low(right, x + 1) - high(left, x)) * 255);
        if (alpha)
          cover(c, x, y, alpha);
      }
    }
  }
}
static void flip(RinzuTerminalCellMask *c) {
  for (int y = 0; y < c->height; ++y)
    for (int x = 0; x < c->width / 2; ++x) {
      size_t a = (size_t)y * c->width + x,
             b = (size_t)y * c->width + c->width - x - 1;
      uint8_t value = c->coverage[a];
      c->coverage[a] = c->coverage[b];
      c->coverage[b] = value;
    }
}
static Point cubic(Point a, Point b, Point c, Point d, double t) {
  double v = 1 - t;
  return (Point){v * v * v * a.x + 3 * v * v * t * b.x + 3 * v * t * t * c.x +
                     t * t * t * d.x,
                 v * v * v * a.y + 3 * v * v * t * b.y + 3 * v * t * t * c.y +
                     t * t * t * d.y};
}
static int steps(RinzuTerminalCellMask *c) {
  return hi(8, lo(128, hi(c->width, c->height)));
}
static void powerline(RinzuTerminalCellMask *c, int scalar) {
  double w = c->width, h = c->height;
  Point p[264];
  int n = 0;
  int base = scalar;
  int mirror = scalar == 0xe0b2 || scalar == 0xe0b3 || scalar == 0xe0b6 ||
               scalar == 0xe0b7 || scalar == 0xe0ba || scalar == 0xe0bb ||
               scalar == 0xe0bd || scalar == 0xe0be || scalar == 0xe0d4;
  if (scalar == 0xe0b2 || scalar == 0xe0b3 || scalar == 0xe0b6 ||
      scalar == 0xe0b7 || scalar == 0xe0ba || scalar == 0xe0bb ||
      scalar == 0xe0be)
    base -= 2;
  if (scalar == 0xe0bd || scalar == 0xe0bf)
    base = 0xe0b9;
  if (scalar == 0xe0d4)
    base = 0xe0d2;
  if (base == 0xe0b0 || base == 0xe0b1) {
    p[n++] = (Point){0, 0};
    p[n++] = (Point){w, h / 2};
    p[n++] = (Point){0, h};
    if (base == 0xe0b0) {
      polygon(c, p, n);
      rect(c, 0, 0, 1, c->height, 255);
    } else
      polyline(c, p, n);
  } else if (base == 0xe0b4 || base == 0xe0b5) {
    double r = low(w, h / 2), inset = base == 0xe0b5 ? low(1, w) : 0;
    const double k = 0.5522847498307936;
    int s = steps(c);
    p[n++] = (Point){0, 0};
    if (base == 0xe0b5)
      p[n++] = (Point){inset, 0};
    for (int i = 1; i <= s; ++i)
      p[n++] = cubic((Point){inset, 0}, (Point){r * k, 0},
                     (Point){r, r - r * k}, (Point){r, r}, (double)i / s);
    p[n++] = (Point){r, h - r};
    for (int i = 1; i <= s; ++i)
      p[n++] = cubic((Point){r, h - r}, (Point){r, h - r + r * k},
                     (Point){r * k, h}, (Point){inset, h}, (double)i / s);
    if (base == 0xe0b5) {
      p[n++] = (Point){0, h};
      polyline(c, p, n);
    } else {
      polygon(c, p, n);
      rect(c, 0, 0, 1, c->height, 255);
    }
  } else if (base == 0xe0b8 || base == 0xe0bc) {
    p[n++] = (Point){0, 0};
    p[n++] = (Point){w, base == 0xe0b8 ? h : 0};
    p[n++] = (Point){0, h};
    polygon(c, p, n);
    rect(c, 0, 0, 1, c->height, 255);
  } else if (base == 0xe0b9) {
    line(c, -0.5, -0.5, w + 0.5, h + 0.5, c->thickness);
  } else if (base == 0xe0d2) {
    double upper = h / 2 - c->thickness / 2.0,
           lower = h / 2 + c->thickness / 2.0;
    Point upperPath[] = {{0, 0}, {w, 0}, {w / 2, upper}, {0, upper}};
    Point lowerPath[] = {{0, h}, {w, h}, {w / 2, lower}, {0, lower}};
    polygon(c, upperPath, 4);
    polygon(c, lowerPath, 4);
  }
  if (mirror)
    flip(c);
}
static void block(RinzuTerminalCellMask *c, int scalar) {
  int w = c->width, h = c->height;
  if (scalar == 0x2580)
    rect(c, 0, 0, w, fraction(1, 2, h), 255);
  else if (scalar <= 0x2587)
    rect(c, 0, h - fraction(scalar - 0x2580, 8, h), w, h, 255);
  else if (scalar == 0x2588)
    rect(c, 0, 0, w, h, 255);
  else if (scalar <= 0x258f)
    rect(c, 0, 0, fraction(0x2590 - scalar, 8, w), h, 255);
  else if (scalar == 0x2590)
    rect(c, w - fraction(1, 2, w), 0, w, h, 255);
  else if (scalar <= 0x2593)
    rect(c, 0, 0, w, h, (scalar - 0x2590) * 64);
  else if (scalar == 0x2594)
    rect(c, 0, 0, w, fraction(1, 8, h), 255);
  else if (scalar == 0x2595)
    rect(c, w - fraction(1, 8, w), 0, w, h, 255);
  else {
    const int masks[] = {4, 8, 1, 13, 9, 7, 11, 2, 6, 14};
    int mask = masks[scalar - 0x2596], left = w - fraction(1, 2, w),
        right = fraction(1, 2, w);
    int top = h - fraction(1, 2, h), bottom = fraction(1, 2, h);
    if (mask & 1)
      rect(c, 0, 0, right, bottom, 255);
    if (mask & 2)
      rect(c, left, 0, w, bottom, 255);
    if (mask & 4)
      rect(c, 0, top, right, h, 255);
    if (mask & 8)
      rect(c, left, top, w, h, 255);
  }
}
static void braille(RinzuTerminalCellMask *c, int scalar) {
  int w = c->width, h = c->height, dot = lo(w / 4, h / 8), xs = w / 4,
      ys = h / 8;
  int xm = xs / 2, ym = ys / 2, xl = w - 2 * xm - xs - 2 * dot,
      yl = h - 2 * ym - 3 * ys - 4 * dot;
  if (xl >= 2 && yl >= 4 && dot == 0) {
    ++dot;
    xl -= 2;
    yl -= 4;
  }
  if (xl >= 2 && xm == 0) {
    ++xm;
    xl -= 2;
  }
  if (yl >= 2 && ym == 0) {
    ++ym;
    yl -= 2;
  }
  if (xl >= 1) {
    ++xs;
    --xl;
  }
  if (yl >= 3) {
    ++ys;
    yl -= 3;
  }
  if (xl >= 2) {
    ++xm;
    xl -= 2;
  }
  if (yl >= 2) {
    ++ym;
    yl -= 2;
  }
  if (xl >= 2 && yl >= 4)
    ++dot;
  const int columns[] = {0, 0, 0, 1, 1, 1, 0, 1},
            rows[] = {0, 1, 2, 0, 1, 2, 3, 3};
  for (int i = 0; i < 8; ++i)
    if (scalar & (1 << i)) {
      int x = xm + columns[i] * (dot + xs), y = ym + rows[i] * (dot + ys);
      rect(c, x, y, x + dot, y + dot, 255);
    }
}

// Packed two-bit up/right/down/left styles: none, light, heavy, double.
static const uint8_t topologies[128] = {
    0x11, 0x22, 0x44, 0x88, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x14, 0x24, 0x18, 0x28, 0x05, 0x06, 0x09, 0x0a, 0x50, 0x60, 0x90, 0xa0,
    0x41, 0x42, 0x81, 0x82, 0x54, 0x64, 0x94, 0x58, 0x98, 0xa4, 0x68, 0xa8,
    0x45, 0x46, 0x85, 0x49, 0x89, 0x86, 0x4a, 0x8a, 0x15, 0x16, 0x25, 0x26,
    0x19, 0x1a, 0x29, 0x2a, 0x51, 0x52, 0x61, 0x62, 0x91, 0x92, 0xa1, 0xa2,
    0x55, 0x56, 0x65, 0x66, 0x95, 0x59, 0x99, 0x96, 0xa5, 0x5a, 0x69, 0xa6,
    0x6a, 0x9a, 0xa9, 0xaa, 0x00, 0x00, 0x00, 0x00, 0x33, 0xcc, 0x34, 0x1c,
    0x3c, 0x07, 0x0d, 0x0f, 0x70, 0xd0, 0xf0, 0x43, 0xc1, 0xc3, 0x74, 0xdc,
    0xfc, 0x47, 0xcd, 0xcf, 0x37, 0x1d, 0x3f, 0x73, 0xd1, 0xf3, 0x77, 0xdd,
    0xff, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x40, 0x10, 0x04,
    0x02, 0x80, 0x20, 0x08, 0x21, 0x48, 0x12, 0x84};

static void box_lines(RinzuTerminalCellMask *c, int packed) {
  int u = packed >> 6, r = (packed >> 4) & 3, d = (packed >> 2) & 3,
      l = packed & 3;
  int a = c->thickness, b = a * 2, w = c->width, h = c->height;
  int ht = hi(0, h - a) / 2, hb = ht + a, hht = hi(0, h - b) / 2, hhb = hht + b;
  int hdt = hi(0, ht - a), hdb = hb + a;
  int vl = hi(0, w - a) / 2, vr = vl + a, vhl = hi(0, w - b) / 2, vhr = vhl + b;
  int vdl = hi(0, vl - a), vdr = vr + a;
  int ub = l == 2 || r == 2   ? hhb
           : l != r || d == u ? (l == 3 || r == 3 ? hdb : hb)
           : !l && !r         ? hb
                              : ht;
  int dt = l == 2 || r == 2   ? hht
           : l != r || u == d ? (l == 3 || r == 3 ? hdt : ht)
           : !l && !r         ? ht
                              : hb;
  int lr = u == 2 || d == 2   ? vhr
           : u != d || l == r ? (u == 3 || d == 3 ? vdr : vr)
           : !u && !d         ? vr
                              : vl;
  int rl = u == 2 || d == 2   ? vhl
           : u != d || r == l ? (u == 3 || d == 3 ? vdl : vl)
           : !u && !d         ? vl
                              : vr;
  if (u == 1)
    rect(c, vl, 0, vr, ub, 255);
  if (u == 2)
    rect(c, vhl, 0, vhr, ub, 255);
  if (u == 3) {
    rect(c, vdl, 0, vl, l == 3 ? ht : ub, 255);
    rect(c, vr, 0, vdr, r == 3 ? ht : ub, 255);
  }
  if (r == 1)
    rect(c, rl, ht, w, hb, 255);
  if (r == 2)
    rect(c, rl, hht, w, hhb, 255);
  if (r == 3) {
    rect(c, u == 3 ? vr : rl, hdt, w, ht, 255);
    rect(c, d == 3 ? vr : rl, hb, w, hdb, 255);
  }
  if (d == 1)
    rect(c, vl, dt, vr, h, 255);
  if (d == 2)
    rect(c, vhl, dt, vhr, h, 255);
  if (d == 3) {
    rect(c, vdl, l == 3 ? hb : dt, vl, h, 255);
    rect(c, vr, r == 3 ? hb : dt, vdr, h, 255);
  }
  if (l == 1)
    rect(c, 0, ht, lr, hb, 255);
  if (l == 2)
    rect(c, 0, hht, lr, hhb, 255);
  if (l == 3) {
    rect(c, 0, hdt, u == 3 ? vl : lr, ht, 255);
    rect(c, 0, hb, d == 3 ? vl : lr, hdb, 255);
  }
}
static void dashes(RinzuTerminalCellMask *c, int horizontal, int count,
                   int thickness, int desired) {
  int extent = horizontal ? c->width : c->height;
  if (extent < count * 2) {
    if (horizontal) {
      int y = hi(0, c->height - c->thickness) / 2;
      rect(c, 0, y, c->width, y + c->thickness, 255);
    } else {
      int x = hi(0, c->width - c->thickness) / 2;
      rect(c, x, 0, x + c->thickness, c->height, 255);
    }
    return;
  }
  int gap = lo(desired, extent / (2 * count)), total = extent - count * gap,
      size = total / count, remaining = total % count;
  int at = horizontal ? gap / 2 : 0;
  int cross = hi(0, (horizontal ? c->height : c->width) - thickness) / 2;
  for (int i = 0; i < count; ++i) {
    int end = at + size;
    if (remaining > 0) {
      --remaining;
      ++end;
    }
    if (horizontal)
      rect(c, at, cross, end, cross + thickness, 255);
    else
      rect(c, cross, at, cross + thickness, end, 255);
    at = end + gap;
  }
}
static void arc(RinzuTerminalCellMask *c, int corner) {
  double a = c->thickness, x = hi(0, c->width - c->thickness) / 2 + a / 2,
         y = hi(0, c->height - c->thickness) / 2 + a / 2;
  double radius = lo(c->width, c->height) / 2.0;
  int down = corner <= 1, right = corner == 0 || corner == 3, s = steps(c);
  double vy = y + (down ? radius : -radius),
         hx = x + (right ? radius : -radius);
  line(c, x, down ? c->height + 0.5 : -0.5, x, vy, a);
  Point start = {x, vy},
        first = {x, y + (down ? 0.25 * radius : -0.25 * radius)};
  Point second = {x + (right ? 0.25 * radius : -0.25 * radius), y},
        end = {hx, y}, previous = start;
  for (int i = 1; i <= s; ++i) {
    Point next = cubic(start, first, second, end, (double)i / s);
    line(c, previous.x, previous.y, next.x, next.y, a);
    previous = next;
  }
  line(c, hx, y, right ? c->width + 0.5 : -0.5, y, a);
}
static void box(RinzuTerminalCellMask *c, int scalar) {
  if (scalar >= 0x2504 && scalar <= 0x250b) {
    dashes(c, scalar % 2 == 0, scalar < 0x2508 ? 3 : 4,
           c->thickness * (scalar % 2 ? 2 : 1), hi(4, c->thickness));
  } else if (scalar >= 0x254c && scalar <= 0x254f) {
    dashes(c, scalar < 0x254e, 2, c->thickness * (scalar % 2 ? 2 : 1),
           c->thickness * (scalar == 0x254c ? 1 : 2));
  } else if (scalar >= 0x256d && scalar <= 0x2570)
    arc(c, scalar - 0x256d);
  else if (scalar >= 0x2571 && scalar <= 0x2573) {
    if (scalar != 0x2572)
      line(c, c->width + 0.5, -0.5, -0.5, c->height + 0.5, c->thickness);
    if (scalar != 0x2571)
      line(c, -0.5, -0.5, c->width + 0.5, c->height + 0.5, c->thickness);
  } else
    box_lines(c, topologies[scalar - 0x2500]);
}
RinzuTerminalCellMask *rinzu_terminal_cell_mask_create(int64_t scalar,
                                                       int64_t width,
                                                       int64_t height,
                                                       int64_t thickness) {
  int supported = (scalar >= 0x2500 && scalar <= 0x259f) ||
                  (scalar >= 0x2800 && scalar <= 0x28ff) ||
                  (scalar >= 0xe0b0 && scalar <= 0xe0bf) || scalar == 0xe0d2 ||
                  scalar == 0xe0d4;
  if (!supported || width < 1 || height < 1 || width > 4096 || height > 4096 ||
      thickness < 1 || thickness > lo((int)width, (int)height))
    return NULL;
  size_t length = (size_t)width * (size_t)height;
  RinzuTerminalCellMask *c = calloc(1, sizeof(*c) + length);
  if (!c)
    _Exit(70);
  c->width = (int)width;
  c->height = (int)height;
  c->thickness = (int)thickness;
  c->bytes = (rinzu_native_byte_array_t){c->coverage, length};
  atomic_fetch_add(&live_bytes, (int64_t)length);
  if (scalar <= 0x257f)
    box(c, (int)scalar);
  else if (scalar <= 0x259f)
    block(c, (int)scalar);
  else if (scalar <= 0x28ff)
    braille(c, (int)scalar);
  else
    powerline(c, (int)scalar);
  return c;
}
int64_t rinzu_terminal_cell_mask_size(RinzuTerminalCellMask *mask) {
  return mask ? (int64_t)mask->bytes.length : -1;
}
const rinzu_native_byte_array_t *
rinzu_terminal_cell_mask_bytes(RinzuTerminalCellMask *mask) {
  return mask ? &mask->bytes : NULL;
}
void rinzu_terminal_cell_mask_destroy(RinzuTerminalCellMask *mask) {
  if (mask) {
    atomic_fetch_sub(&live_bytes, (int64_t)mask->bytes.length);
    free(mask);
  }
}
int64_t rinzu_terminal_cell_mask_live_bytes(void) {
  return atomic_load(&live_bytes);
}
