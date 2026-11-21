// Test-only injection into this process's own AppKit window and responder.
#include "desktop_test.h"
#import <AppKit/AppKit.h>
#import <QuartzCore/CAMetalLayer.h>
#include <stdio.h>

static NSWindow *test_window(void) {
  if (![NSThread isMainThread])
    return nil;
  for (NSWindow *window in NSApp.windows)
    if (window.visible && window.contentView)
      return window;
  return nil;
}

static NSView *test_surface(NSView *view) {
  if ([view.accessibilityIdentifier isEqualToString:@"terminal-output"])
    return view;
  for (NSView *child in view.subviews) {
    NSView *surface = test_surface(child);
    if (surface)
      return surface;
  }
  return nil;
}

int64_t rinzu_terminal_test_describe_surface(void) {
  @autoreleasepool {
    NSWindow *window = test_window();
    NSView *surface = test_surface(window.contentView);
    if (!window || !surface) {
      fprintf(stderr, "DESKTOP_SURFACE: window=%d surface=%d\n", window != nil,
              surface != nil);
      return -1;
    }
    CGSize pixels = CGSizeZero;
    if ([surface.layer isKindOfClass:CAMetalLayer.class])
      pixels = ((CAMetalLayer *)surface.layer).drawableSize;
    fprintf(stderr,
            "DESKTOP_SURFACE: active=%d visible=%d minimized=%d on-space=%d "
            "occluded=%d hidden=%d bounds=%.2fx%.2f drawable=%.2fx%.2f\n",
            NSApp.active, window.visible, window.miniaturized,
            window.onActiveSpace,
            !(window.occlusionState & NSWindowOcclusionStateVisible),
            surface.hiddenOrHasHiddenAncestor, surface.bounds.size.width,
            surface.bounds.size.height, pixels.width, pixels.height);
    return 0;
  }
}

int64_t rinzu_terminal_test_focused(void) {
  @autoreleasepool {
    NSWindow *window = test_window();
    NSResponder *responder = window.firstResponder;
    return window && [responder isKindOfClass:NSView.class] &&
           [((NSView *)responder).accessibilityIdentifier
               isEqualToString:@"terminal-output"];
  }
}

int64_t rinzu_terminal_test_key(int64_t code, int64_t modifiers,
                                const uint8_t *text, size_t length,
                                int64_t repeat) {
  @autoreleasepool {
    NSWindow *window = test_window();
    if (!window || !rinzu_terminal_test_focused() || code < 0 ||
        code > UINT16_MAX || length > 65536)
      return -1;
    NSString *characters =
        [[NSString alloc] initWithBytes:text
                                 length:length
                               encoding:NSUTF8StringEncoding];
    if (!characters)
      return -2;
    NSEvent *event = [NSEvent keyEventWithType:NSEventTypeKeyDown
                                      location:NSZeroPoint
                                 modifierFlags:(NSEventModifierFlags)modifiers
                                     timestamp:0
                                  windowNumber:window.windowNumber
                                       context:nil
                                    characters:characters
                   charactersIgnoringModifiers:characters
                                     isARepeat:repeat != 0
                                       keyCode:(unsigned short)code];
    [NSApp sendEvent:event];
    return 0;
  }
}

int64_t rinzu_terminal_test_close(int64_t quit) {
  @autoreleasepool {
    NSWindow *window = test_window();
    if (!window)
      return -1;
    if (quit)
      [NSApp terminate:nil];
    else
      [window performClose:nil];
    return 0;
  }
}

// In-process notifications only; no system preferences or installed fonts
// change.
int64_t rinzu_terminal_test_environment(int64_t reason) {
  @autoreleasepool {
    if (!NSThread.isMainThread)
      return -1;
    if (reason == 1)
      [NSNotificationCenter.defaultCenter
          postNotificationName:NSFontSetChangedNotification
                        object:nil];
    else if (reason == 2)
      [NSWorkspace.sharedWorkspace.notificationCenter
          postNotificationName:
              NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification
                        object:nil];
    else
      return -2;
    return 0;
  }
}
