#include "clock.h"
#include <time.h>
int64_t rz_scene_time(void) {
  return (int64_t)clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
}
