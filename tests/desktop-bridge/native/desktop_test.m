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

static CAMetalLayer *test_metal_layer(NSView *surface) {
  CALayer *layer = surface.layer;
  if ([layer isKindOfClass:CAMetalLayer.class])
    return (CAMetalLayer *)layer;
  for (CALayer *child in layer.sublayers)
    if ([child isKindOfClass:CAMetalLayer.class])
      return (CAMetalLayer *)child;
  return nil;
}

// Inspect the displayed layers, independently of the size of the next drawable.
int64_t rinzu_terminal_test_unscaled_surfaces(void) {
  @autoreleasepool {
    int64_t count = 0;
    NSWindow *window = NSApp.keyWindow ?: test_window();
    for (NSView *view in window.contentView.subviews) {
      if (view.hiddenOrHasHiddenAncestor ||
          (![view.accessibilityIdentifier isEqualToString:@"terminal-output"] &&
           ![view.accessibilityIdentifier isEqualToString:@"cell-ui"]))
        continue;
      CAMetalLayer *layer = test_metal_layer(view);
      if (![layer.contentsGravity isEqualToString:kCAGravityTopLeft] ||
          !layer.masksToBounds ||
          layer.contentsScale != view.window.backingScaleFactor)
        return -1;
      ++count;
    }
    return count;
  }
}

int64_t rinzu_terminal_test_window_opacity(_Bool translucent) {
  @autoreleasepool {
    NSWindow *window = NSApp.keyWindow;
    if (!window || window.opaque == translucent)
      return -1;
    CGFloat alpha = window.backgroundColor.alphaComponent;
    if (translucent ? !(alpha > 0.0 && alpha < 0.005) : alpha != 1.0)
      return -2;
    for (NSWindowButton kind = NSWindowCloseButton; kind <= NSWindowZoomButton;
         ++kind) {
      NSButton *button = [window standardWindowButton:kind];
      if (!button || button.hiddenOrHasHiddenAncestor ||
          button.alphaValue <= 0.0)
        return -3;
    }
    int64_t surfaces = 0;
    for (NSView *view in window.contentView.subviews) {
      if (![view.accessibilityIdentifier isEqualToString:@"terminal-output"])
        continue;
      CAMetalLayer *layer = test_metal_layer(view);
      if (!layer || layer.opaque == translucent)
        return -4;
      ++surfaces;
    }
    return surfaces;
  }
}

static NSTextInputContext *saved_input_context;
static NSString *saved_input_source;
static NSData *captured_input;
static id marked_key_monitor;
static int64_t marked_key_count;

int64_t rinzu_terminal_test_watch_marked_key(int64_t code) {
  @autoreleasepool {
    if (![NSThread isMainThread])
      return -1;
    if (code == -1) {
      if (marked_key_monitor)
        [NSEvent removeMonitor:marked_key_monitor];
      marked_key_monitor = nil;
      return marked_key_count;
    }
    NSView<NSTextInputClient> *view =
        (id)test_surface(test_window().contentView);
    if (code < 0 || code > UINT16_MAX || marked_key_monitor ||
        ![view conformsToProtocol:@protocol(NSTextInputClient)])
      return -2;
    marked_key_count = 0;
    __weak NSView<NSTextInputClient> *target = view;
    // Observe the key before AppKit can clear marked text. Leave delivery
    // intact.
    marked_key_monitor = [NSEvent
        addLocalMonitorForEventsMatchingMask:NSEventMaskKeyDown
                                     handler:^NSEvent *(NSEvent *event) {
                                       NSView<NSTextInputClient> *tracked =
                                           target;
                                       NSWindow *window = tracked.window;
                                       if (tracked.hasMarkedText &&
                                           window.isKeyWindow &&
                                           (!event.window ||
                                            event.window == window) &&
                                           window.firstResponder == tracked &&
                                           !event.isARepeat) {
                                         if (event.keyCode == code)
                                           ++marked_key_count;
                                         else
                                           marked_key_count = 0;
                                       }
                                       return event;
                                     }];
    return marked_key_monitor ? 0 : -3;
  }
}

int64_t rinzu_terminal_test_accessibility(int64_t mode) {
  @autoreleasepool {
    NSView *view = test_surface(test_window().contentView);
    NSString *text = view.accessibilityValue;
    NSRange marker = [text rangeOfString:@"PH5:AX:日😀"
                                 options:NSBackwardsSearch];
    if (!view || marker.location == NSNotFound ||
        ![view.accessibilityRole isEqualToString:NSAccessibilityTextAreaRole] ||
        !view.isAccessibilityFocused)
      return -1;
    NSRange selected = NSMakeRange(marker.location + 7, 3);
    if (mode == 0) {
      view.accessibilitySelectedTextRange = selected;
      return 0;
    }
    if (mode == 2) {
      view.accessibilitySelectedTextRange = NSMakeRange(selected.location, 0);
      return 0;
    }
    if (![view.accessibilitySelectedText isEqualToString:@"日😀"] ||
        !NSEqualRanges(view.accessibilitySelectedTextRange, selected))
      return -2;
    NSRect rect = [view accessibilityFrameForRange:selected];
    NSRange visible = view.accessibilityVisibleCharacterRange;
    NSInteger line =
        [view accessibilityLineForIndex:(NSInteger)selected.location];
    NSRange lineRange = [view accessibilityRangeForLine:line];
    NSRange emoji =
        [view accessibilityRangeForIndex:(NSInteger)selected.location + 2];
    if (rect.size.width <= 0 || rect.size.height <= 0 ||
        !NSLocationInRange(selected.location, visible) ||
        !NSLocationInRange(selected.location, lineRange) ||
        !NSEqualRanges(emoji, NSMakeRange(selected.location + 1, 2)) ||
        ![[view accessibilityStringForRange:selected] isEqualToString:@"日😀"])
      return -3;
    NSRange hit =
        [view accessibilityRangeForPosition:NSMakePoint(NSMinX(rect) + 1,
                                                        NSMidY(rect))];
    if (!NSEqualRanges(hit, NSMakeRange(selected.location, 1)))
      return -4;
    NSPoint origin = view.window.frame.origin;
    [view.window setFrameOrigin:NSMakePoint(origin.x + 17, origin.y + 11)];
    NSRect moved = [view accessibilityFrameForRange:selected];
    [view.window setFrameOrigin:origin];
    if (fabs(moved.origin.x - rect.origin.x - 17) > 0.01 ||
        fabs(moved.origin.y - rect.origin.y - 11) > 0.01)
      return -5;
    return 0;
  }
}

int64_t rinzu_terminal_test_input_queue(void) {
  @autoreleasepool {
    NSView *view = test_surface(test_window().contentView);
    id control = [view valueForKey:@"control"];
    id owner = [control valueForKey:@"owner"];
    return [[owner valueForKey:@"count"] longLongValue];
  }
}

int64_t rinzu_terminal_test_input_source(int64_t mode) {
  @autoreleasepool {
    if (!NSThread.isMainThread)
      return -1;
    if (mode == 3) {
      if (saved_input_source)
        saved_input_context.selectedKeyboardInputSource = saved_input_source;
      saved_input_context = nil;
      saved_input_source = nil;
      captured_input = nil;
      return 0;
    }
    NSView *view = test_surface(test_window().contentView);
    NSTextInputContext *context = view.inputContext;
    if (!context)
      return -2;
    if (!saved_input_context) {
      saved_input_context = context;
      saved_input_source = context.selectedKeyboardInputSource;
      fprintf(stderr, "INPUT-SOURCES:%s\n",
              [context.keyboardInputSources.description UTF8String]);
    }
    for (NSString *source in context.keyboardInputSources) {
      BOOL match = mode == 0 ? ([source isEqual:@"com.apple.keylayout.ABC"] ||
                                [source isEqual:@"com.apple.keylayout.US"])
                             : ([source containsString:@"Japanese"] &&
                                [source containsString:@"Romaji"]);
      if (match) {
        context.selectedKeyboardInputSource = source;
        fprintf(stderr, "INPUT-SOURCE:%s\n", source.UTF8String);
        return [context.selectedKeyboardInputSource isEqual:source] ? 0 : -3;
      }
    }
    return 77;
  }
}

int64_t rinzu_terminal_test_input_text(int64_t kind, const uint8_t *bytes,
                                       size_t length, int64_t location,
                                       int64_t selected_length,
                                       int64_t replacement,
                                       int64_t replacement_length) {
  @autoreleasepool {
    NSView<NSTextInputClient> *view =
        (id)test_surface(test_window().contentView);
    if (!view || ![view conformsToProtocol:@protocol(NSTextInputClient)] ||
        length > 65536 || location < 0 || selected_length < 0 ||
        replacement < -1 || replacement_length < 0)
      return -1;
    NSString *text = [[NSString alloc] initWithBytes:bytes
                                              length:length
                                            encoding:NSUTF8StringEncoding];
    if (!text)
      return -2;
    NSRange range =
        NSMakeRange(replacement < 0 ? NSNotFound : (NSUInteger)replacement,
                    (NSUInteger)replacement_length);
    if (kind == 0)
      [view setMarkedText:text
             selectedRange:NSMakeRange((NSUInteger)location,
                                       (NSUInteger)selected_length)
          replacementRange:range];
    else if (kind == 1)
      [view insertText:text replacementRange:range];
    else if (kind == 2)
      [view unmarkText];
    else if (kind == 3)
      [view doCommandBySelector:@selector(cancelOperation:)];
    else
      return -3;
    return 0;
  }
}

int64_t rinzu_terminal_test_input_capture(int64_t index) {
  @autoreleasepool {
    if (index == -2) {
      NSView<NSTextInputClient> *view =
          (id)test_surface(test_window().contentView);
      return ([[view valueForKey:@"inputActive"] boolValue] ? 1 : 0) |
             ([[view valueForKey:@"inputEnabled"] boolValue] ? 2 : 0) |
             ([view isAccessibilityFocused] ? 4 : 0) |
             (view.hasMarkedText ? 8 : 0) |
             ([[view valueForKey:@"inputPending"] boolValue] ? 16 : 0);
    }
    if (index == -1) {
      NSView<NSTextInputClient> *view =
          (id)test_surface(test_window().contentView);
      if (!view.hasMarkedText)
        return -1;
      NSRange actual = NSMakeRange(NSNotFound, 0);
      NSAttributedString *value =
          [view attributedSubstringForProposedRange:view.markedRange
                                        actualRange:&actual];
      NSRect candidate = [view firstRectForCharacterRange:view.selectedRange
                                              actualRange:NULL];
      if (!value || !NSEqualRanges(actual, view.markedRange) ||
          candidate.size.height <= 0 || candidate.size.width < 0)
        return -2;
      captured_input = [value.string dataUsingEncoding:NSUTF8StringEncoding];
      return (int64_t)captured_input.length;
    }
    if (index < 0 || (uint64_t)index >= captured_input.length)
      return -3;
    return ((const uint8_t *)captured_input.bytes)[index];
  }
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
    CAMetalLayer *layer = test_metal_layer(surface);
    CGSize pixels = layer ? layer.drawableSize : CGSizeZero;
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
    NSResponder *responder = window.firstResponder;
    BOOL panel = [responder isKindOfClass:NSView.class] &&
                 [((NSView *)responder).accessibilityIdentifier
                     isEqualToString:@"cell-ui"];
    if (!window || (!panel && !rinzu_terminal_test_focused()) || code < 0 ||
        code > UINT16_MAX || length > 65536)
      return -1;
    NSString *characters =
        [[NSString alloc] initWithBytes:text
                                 length:length
                               encoding:NSUTF8StringEncoding];
    if (!characters)
      return -2;
    NSEvent *event =
        [NSEvent keyEventWithType:NSEventTypeKeyDown
                               location:NSZeroPoint
                          modifierFlags:(NSEventModifierFlags)modifiers
                              timestamp:NSProcessInfo.processInfo.systemUptime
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
