// Test-only injection into this process's own AppKit window and responder.
#include "desktop_test.h"
#import <AppKit/AppKit.h>

static NSWindow *test_window(void) {
  if (![NSThread isMainThread])
    return nil;
  for (NSWindow *window in NSApp.windows)
    if (window.visible && window.contentView)
      return window;
  return nil;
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
