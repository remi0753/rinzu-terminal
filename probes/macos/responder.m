#import "responder.h"

#import <AppKit/AppKit.h>
#include <pthread.h>

int64_t rinzu_terminal_probe_keys(void) {
  @try {
    if (!pthread_main_np() || !NSApp.isRunning)
      return -1;
    NSWindow *window = nil;
    for (NSWindow *candidate in NSApp.windows) {
      NSResponder *focused = candidate.firstResponder;
      if ([focused isKindOfClass:[NSView class]] &&
          focused != candidate.contentView) {
        if (window)
          return -2;
        window = candidate;
      }
    }
    if (!window)
      return -2;
    NSResponder *responder = window.firstResponder;

    NSEventType types[] = {NSEventTypeKeyDown, NSEventTypeKeyUp};
    for (unsigned index = 0; index < sizeof(types) / sizeof(types[0]);
         ++index) {
      NSEvent *event =
          [NSEvent keyEventWithType:types[index]
                                 location:NSZeroPoint
                            modifierFlags:NSEventModifierFlagShift
                                timestamp:NSProcessInfo.processInfo.systemUptime
                             windowNumber:window.windowNumber
                                  context:nil
                               characters:@"A"
              charactersIgnoringModifiers:@"a"
                                isARepeat:types[index] == NSEventTypeKeyDown
                                  keyCode:0];
      if (!event)
        return -3;
      // Exercise the surface responder without depending on activation timing.
      if (types[index] == NSEventTypeKeyDown)
        [responder keyDown:event];
      else
        [responder keyUp:event];
    }
    return [responder conformsToProtocol:@protocol(NSTextInputClient)] ? 1 : 0;
  } @catch (NSException *exception) {
    (void)exception;
    return -4;
  }
}
