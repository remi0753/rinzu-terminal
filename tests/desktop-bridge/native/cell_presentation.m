#include "desktop_test.h"
#import <AppKit/AppKit.h>
#import <Metal/Metal.h>
#import <QuartzCore/QuartzCore.h>
#import <objc/runtime.h>
#include <os/lock.h>
#include <time.h>

enum { sampleLimit = 2048 };
typedef id<CAMetalDrawable> (*NextDrawable)(CAMetalLayer *, SEL);

static NSWindow *observedWindow;
static NSWindowLevel previousLevel;
static CAMetalLayer *observedLayer;
static Method nextDrawableMethod;
static NextDrawable originalNextDrawable;
static os_unfair_lock sampleLock = OS_UNFAIR_LOCK_INIT;
static uint64_t captureGeneration;
static int64_t drawableCount;
static double displayTimes[sampleLimit];
static int64_t drawableBegins[sampleLimit];
static int64_t drawableAcquired[sampleLimit];

static CAMetalLayer *metal_layer(CALayer *layer) {
  if ([layer isKindOfClass:CAMetalLayer.class])
    return (CAMetalLayer *)layer;
  for (CALayer *child in layer.sublayers) {
    CAMetalLayer *match = metal_layer(child);
    if (match)
      return match;
  }
  return nil;
}

static CAMetalLayer *cell_layer(NSView *view) {
  if ([view.accessibilityIdentifier isEqualToString:@"cell-ui"])
    return metal_layer(view.layer);
  for (NSView *child in view.subviews) {
    CAMetalLayer *match = cell_layer(child);
    if (match)
      return match;
  }
  return nil;
}

// This hook lives in the acceptance fixture. Only the command UI surface of
// its window contributes samples. Metal calls the handler off the Main Domain.
static id<CAMetalDrawable> observe_drawable(CAMetalLayer *layer, SEL selector) {
  int64_t begin = (int64_t)clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
  id<CAMetalDrawable> drawable = originalNextDrawable(layer, selector);
  int64_t acquired = (int64_t)clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
  if (!drawable || !NSThread.isMainThread)
    return drawable;
  if (layer != observedLayer)
    observedLayer = cell_layer(observedWindow.contentView);
  if (layer != observedLayer)
    return drawable;

  os_unfair_lock_lock(&sampleLock);
  int64_t index = drawableCount++;
  uint64_t generation = captureGeneration;
  if (index < sampleLimit) {
    displayTimes[index] = -1.0;
    drawableBegins[index] = begin;
    drawableAcquired[index] = acquired;
  }
  os_unfair_lock_unlock(&sampleLock);
  if (index < sampleLimit) {
    [drawable addPresentedHandler:^(id<MTLDrawable> shown) {
      double time = shown.presentedTime;
      os_unfair_lock_lock(&sampleLock);
      if (captureGeneration == generation)
        displayTimes[index] = time;
      os_unfair_lock_unlock(&sampleLock);
    }];
  }
  return drawable;
}

static void clear_samples(void) {
  os_unfair_lock_lock(&sampleLock);
  ++captureGeneration;
  drawableCount = 0;
  os_unfair_lock_unlock(&sampleLock);
}

int64_t rinzu_terminal_test_cell_presentation_start(void) {
  if (!NSThread.isMainThread || nextDrawableMethod)
    return -1;
  for (NSWindow *window in NSApp.orderedWindows) {
    if (window.visible && !window.miniaturized && window.screen) {
      observedWindow = window;
      break;
    }
  }
  if (!observedWindow)
    return -2;
  Method method =
      class_getInstanceMethod(CAMetalLayer.class, @selector(nextDrawable));
  if (!method) {
    observedWindow = nil;
    return -3;
  }
  // Measure visible frames even if a background test runner becomes
  // active during the 30-second shell trial. Only lift this fixture's
  // window for that opt-in measurement. Do not change input focus again.
  previousLevel = observedWindow.level;
  if (NSProcessInfo.processInfo.environment[@"RINZU_RZUI_TEST_SHELL"].length ||
      NSProcessInfo.processInfo.environment[@"RINZU_RZUI_TEST_WINDOW"].length)
    observedWindow.level = NSFloatingWindowLevel;
  [NSApp activate];
  [observedWindow makeKeyAndOrderFront:nil];
  clear_samples();
  nextDrawableMethod = method;
  originalNextDrawable = (NextDrawable)method_getImplementation(method);
  method_setImplementation(method, (IMP)observe_drawable);
  return observedWindow.screen.maximumFramesPerSecond;
}

int64_t rinzu_terminal_test_cell_presentation_reset(void) {
  if (!NSThread.isMainThread || !nextDrawableMethod || !observedLayer)
    return -1;
  clear_samples();
  return 0;
}

int64_t rinzu_terminal_test_cell_presentation_stop(void) {
  if (!NSThread.isMainThread || !nextDrawableMethod)
    return -1;
  method_setImplementation(nextDrawableMethod, (IMP)originalNextDrawable);
  clear_samples();
  nextDrawableMethod = NULL;
  observedLayer = nil;
  observedWindow.level = previousLevel;
  observedWindow = nil;
  return 0;
}

void rinzu_terminal_test_cell_presentation(struct RzCellPresentation *output) {
  struct RzCellPresentation result = {0};
  if (NSThread.isMainThread && nextDrawableMethod) {
    CGSize size = observedLayer.drawableSize;
    result.width = (int64_t)size.width;
    result.height = (int64_t)size.height;
    result.displayHz = observedWindow.screen.maximumFramesPerSecond;
    os_unfair_lock_lock(&sampleLock);
    result.drawables = drawableCount;
    for (int64_t i = 0; i < MIN(drawableCount, sampleLimit); ++i) {
      double time = displayTimes[i];
      result.presented += time > 0.0;
      result.dropped += time == 0.0;
      result.pending += time < 0.0;
    }
    os_unfair_lock_unlock(&sampleLock);
  }
  *output = result;
}

double rinzu_terminal_test_cell_presentation_time(int64_t index) {
  os_unfair_lock_lock(&sampleLock);
  double result = index >= 0 && index < MIN(drawableCount, sampleLimit)
                      ? displayTimes[index]
                      : -1.0;
  os_unfair_lock_unlock(&sampleLock);
  return result;
}

void rinzu_terminal_test_cell_drawable(int64_t index,
                                       struct RzCellDrawable *output) {
  struct RzCellDrawable result = {0};
  os_unfair_lock_lock(&sampleLock);
  if (index >= 0 && index < MIN(drawableCount, sampleLimit)) {
    result.begin = drawableBegins[index];
    result.acquired = drawableAcquired[index];
    result.shown = (int64_t)(displayTimes[index] * 1000000000.0);
  }
  os_unfair_lock_unlock(&sampleLock);
  *output = result;
}
