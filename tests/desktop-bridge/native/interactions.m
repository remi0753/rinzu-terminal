// OS injection and observation for this process only. Never linked into
// product.
#include "desktop_test.h"
#import <AppKit/AppKit.h>
#include <libproc.h>
#import <objc/runtime.h>
#include <sys/proc_info.h>
#include <unistd.h>

static BOOL test_descendant(pid_t process, pid_t ancestor) {
  // The Rinzu CLI can start a separate process for the compiled program.
  for (int hop = 0; hop < 2 && process > 1; ++hop) {
    struct proc_bsdinfo info;
    if (proc_pidinfo(process, PROC_PIDTBSDINFO, 0, &info, sizeof(info)) !=
        (int)sizeof(info))
      return NO;
    process = (pid_t)info.pbi_ppid;
    if (process == ancestor)
      return YES;
  }
  return NO;
}

// Cooperative activation is confined to the test's child app or its parent.
int64_t rinzu_terminal_test_transfer_focus(int64_t pid) {
  @autoreleasepool {
    if (!NSThread.isMainThread || pid < 1 || pid > INT32_MAX)
      return -1;
    pid_t target_pid = (pid_t)pid;
    pid_t self = getpid();
    if (!test_descendant(target_pid, self) &&
        !test_descendant(self, target_pid))
      return -2;
    NSRunningApplication *target = [NSRunningApplication
        runningApplicationWithProcessIdentifier:target_pid];
    if (!target)
      return -2;
    if (@available(macOS 14.0, *)) {
      [NSApp yieldActivationToApplication:target];
    }
    return [target activateWithOptions:0] ? 0 : -3;
  }
}

static NSView *surface_in(NSView *root, NSString *identifier) {
  if ([root.accessibilityIdentifier isEqualToString:identifier])
    return root;
  for (NSView *child in root.subviews) {
    NSView *result = surface_in(child, identifier);
    if (result)
      return result;
  }
  return nil;
}
static NSView *surface(void) {
  if (!NSThread.isMainThread)
    return nil;
  for (NSWindow *window in NSApp.windows) {
    NSView *result = surface_in(window.contentView, @"terminal-output");
    if (result)
      return result;
  }
  return nil;
}

// AppKit defers terminate: while a sheet is attached on this host. Exercise
// the owned delegate proposal explicitly, through the real SDK event route.
int64_t rinzu_terminal_test_quit_proposal(void) {
  @autoreleasepool {
    NSView *view = surface();
    id<NSApplicationDelegate> delegate = NSApp.delegate;
    if (!view || !view.window.attachedSheet ||
        ![delegate respondsToSelector:@selector(applicationShouldTerminate:)])
      return -1;
    return [delegate applicationShouldTerminate:NSApp] == NSTerminateCancel
               ? 0
               : -2;
  }
}

// A private pasteboard exercises the SDK's real OS read/write path while the
// user's general pasteboard remains untouched. Count content reads separately.
@interface RZTerminalPasteboardProbe : NSProxy {
  NSPasteboard *_target;
  int64_t _reads, _writes;
}
@property(nonatomic, strong) NSPasteboard *target;
@property(nonatomic) int64_t reads, writes;
@end
@implementation RZTerminalPasteboardProbe
@synthesize target = _target, reads = _reads, writes = _writes;
- (NSMethodSignature *)methodSignatureForSelector:(SEL)selector {
  return [_target methodSignatureForSelector:selector];
}
- (void)forwardInvocation:(NSInvocation *)invocation {
  if (invocation.selector == @selector(stringForType:))
    ++_reads;
  if (invocation.selector == @selector(setString:forType:))
    ++_writes;
  [invocation invokeWithTarget:_target];
}
@end
static RZTerminalPasteboardProbe *pasteboard_probe;
static id saved_pasteboard, pasteboard_owner;
static IMP saved_open_url;
static int64_t opened_urls;
static NSString *opened_url;
static BOOL capture_open_url(id workspace, SEL selector, NSURL *url) {
  (void)workspace;
  (void)selector;
  ++opened_urls;
  opened_url = [url.absoluteString copy];
  return YES;
}

static NSButton *sheet_button(NSView *root, BOOL approve) {
  if ([root isKindOfClass:NSButton.class]) {
    NSButton *button = (id)root;
    if (approve ? ([button.title isEqualToString:@"Allow"] ||
                   [button.title isEqualToString:@"Paste"])
                : [button.title isEqualToString:@"Cancel"])
      return button;
  }
  for (NSView *child in root.subviews) {
    NSButton *button = sheet_button(child, approve);
    if (button)
      return button;
  }
  return nil;
}

int64_t rinzu_terminal_test_interaction(int64_t mode) {
  @autoreleasepool {
    NSView *view = surface();
    if (!view)
      return -1;
    if (mode == 0) {
      if (pasteboard_probe)
        return -2;
      pasteboard_owner = [[view valueForKey:@"control"] valueForKey:@"owner"];
      saved_pasteboard = [pasteboard_owner valueForKey:@"pasteboard"];
      pasteboard_probe = [RZTerminalPasteboardProbe alloc];
      pasteboard_probe.target = NSPasteboard.pasteboardWithUniqueName;
      [pasteboard_owner setValue:pasteboard_probe forKey:@"pasteboard"];
      Method method =
          class_getInstanceMethod(NSWorkspace.class, @selector(openURL:));
      saved_open_url = method_setImplementation(method, (IMP)capture_open_url);
      opened_urls = 0;
      return 0;
    }
    if (mode == 1)
      return pasteboard_probe.reads;
    if (mode == 2)
      return pasteboard_probe.writes;
    if (mode == 3)
      return opened_urls;
    if (mode == 4)
      return [opened_url isEqualToString:@"https://example.com/rinzu-test"] ? 1
                                                                            : 0;
    if (mode == 7)
      return NSApp.active ? 1 : 0;
    if (mode == 6) {
      [NSApp activateIgnoringOtherApps:YES];
      [view.window makeKeyAndOrderFront:nil];
      [view.window makeFirstResponder:view];
      return 0;
    }
    if (mode == 10)
      return view.window.attachedSheet != nil;
    if (mode == 11 || mode == 12) {
      NSButton *button =
          sheet_button(view.window.attachedSheet.contentView, mode == 12);
      if (!button)
        return -3;
      [button performClick:nil];
      return 0;
    }
    if (mode == 15)
      return [[view valueForKey:@"explicitCursor"]
          isEqual:NSCursor.pointingHandCursor];
    if (mode >= 20 && mode <= 22) {
      NSInteger action = 5101 + (mode - 20);
      for (NSMenuItem *top in NSApp.mainMenu.itemArray)
        for (NSMenuItem *item in top.submenu.itemArray)
          if (item.tag == action) {
            return [NSApp sendAction:item.action to:item.target from:item] ? 0
                                                                           : -4;
          }
      return -5;
    }
    if (mode == 30) {
      [pasteboard_owner setValue:saved_pasteboard forKey:@"pasteboard"];
      [pasteboard_probe.target releaseGlobally];
      pasteboard_probe = nil;
      saved_pasteboard = nil;
      pasteboard_owner = nil;
      if (saved_open_url)
        method_setImplementation(
            class_getInstanceMethod(NSWorkspace.class, @selector(openURL:)),
            saved_open_url);
      saved_open_url = NULL;
      opened_url = nil;
      return 0;
    }
    return -6;
  }
}

int64_t rinzu_terminal_test_keyboard(int64_t kind, int64_t code,
                                     int64_t modifiers, const uint8_t *text,
                                     size_t length, const uint8_t *unmodified,
                                     size_t base_length, int64_t repeat) {
  @autoreleasepool {
    NSView *view = surface();
    if (!view || kind < 0 || kind > 2 || code < 0 || code > UINT16_MAX ||
        length > 65536 || base_length > 65536)
      return -1;
    NSString *characters =
        [[NSString alloc] initWithBytes:text
                                 length:length
                               encoding:NSUTF8StringEncoding];
    NSString *base = [[NSString alloc] initWithBytes:unmodified
                                              length:base_length
                                            encoding:NSUTF8StringEncoding];
    if (!characters || !base)
      return -2;
    NSEventType type = kind == 0   ? NSEventTypeKeyDown
                       : kind == 1 ? NSEventTypeKeyUp
                                   : NSEventTypeFlagsChanged;
    NSEvent *event =
        [NSEvent keyEventWithType:type
                               location:NSZeroPoint
                          modifierFlags:(NSEventModifierFlags)modifiers
                              timestamp:NSProcessInfo.processInfo.systemUptime
                           windowNumber:view.window.windowNumber
                                context:nil
                             characters:characters
            charactersIgnoringModifiers:base
                              isARepeat:repeat != 0
                                keyCode:(unsigned short)code];
    if (kind == 1)
      [view keyUp:event];
    else if (kind == 2)
      [view flagsChanged:event];
    else
      [NSApp sendEvent:event];
    return 0;
  }
}

// AppKit's synthetic mouseEventWithType: reports button zero even for
// right-button types. Give the custom input view the physical button number.
@interface RZTerminalButtonEvent : NSEvent
@property(nonatomic) NSPoint point;
@property(nonatomic) NSInteger physicalButton;
@property(nonatomic) NSEventType eventType;
@property(nonatomic) NSEventModifierFlags mods;
@end
@implementation RZTerminalButtonEvent
- (NSEventType)type {
  return self.eventType;
}
- (NSPoint)locationInWindow {
  return self.point;
}
- (NSEventModifierFlags)modifierFlags {
  return self.mods;
}
- (NSInteger)buttonNumber {
  return self.physicalButton;
}
- (NSInteger)clickCount {
  return 1;
}
@end

@interface RZTerminalScrollEvent : NSEvent
@property(nonatomic) NSPoint point;
@property(nonatomic) double x, y;
@property(nonatomic) int64_t mods, scrollPhase, momentum;
@property(nonatomic) BOOL precise;
@end
@implementation RZTerminalScrollEvent
- (NSEventType)type {
  return NSEventTypeScrollWheel;
}
- (NSPoint)locationInWindow {
  return self.point;
}
- (NSEventModifierFlags)modifierFlags {
  return (NSEventModifierFlags)self.mods;
}
- (CGFloat)scrollingDeltaX {
  return self.x;
}
- (CGFloat)scrollingDeltaY {
  return self.y;
}
- (BOOL)hasPreciseScrollingDeltas {
  return self.precise;
}
- (NSEventPhase)phase {
  return (NSEventPhase)self.scrollPhase;
}
- (NSEventPhase)momentumPhase {
  return (NSEventPhase)self.momentum;
}
@end
static NSUInteger injected_buttons;
static NSUInteger pressed_buttons(id cls, SEL selector) {
  (void)cls;
  (void)selector;
  return injected_buttons;
}
static int64_t dispatch_pointer(NSView *view, int64_t kind, double x, double y,
                                int64_t button, int64_t modifiers, double dx,
                                double dy, int64_t phase, int64_t momentum,
                                int64_t precise, int64_t uptime_ns) {
  @autoreleasepool {
    if (!view || kind < 8 || kind > 11 || button < 0 || button > 2)
      return -1;
    NSPoint local =
        NSMakePoint(x, view.isFlipped ? y : NSHeight(view.bounds) - y);
    NSPoint point = [view convertPoint:local toView:nil];
    if (kind == 11) {
      RZTerminalScrollEvent *event = [RZTerminalScrollEvent new];
      event.point = point;
      event.x = dx;
      event.y = dy;
      event.mods = modifiers;
      event.scrollPhase = phase;
      event.momentum = momentum;
      event.precise = precise != 0;
      [view scrollWheel:event];
      return 0;
    }
    NSEventType type = kind == 8   ? NSEventTypeLeftMouseDown
                       : kind == 9 ? NSEventTypeLeftMouseUp
                                   : NSEventTypeMouseMoved;
    if (button == 1)
      type = kind == 8   ? NSEventTypeRightMouseDown
             : kind == 9 ? NSEventTypeRightMouseUp
                         : NSEventTypeRightMouseDragged;
    if (button == 2)
      type = kind == 8   ? NSEventTypeOtherMouseDown
             : kind == 9 ? NSEventTypeOtherMouseUp
                         : NSEventTypeOtherMouseDragged;
    if (button == 0 && kind == 10 && injected_buttons)
      type = NSEventTypeLeftMouseDragged;
    if (kind == 8)
      injected_buttons |= (1u << button);
    NSEvent *event;
    if (button != 0) {
      RZTerminalButtonEvent *press = [RZTerminalButtonEvent new];
      press.eventType = type;
      press.point = point;
      press.mods = (NSEventModifierFlags)modifiers;
      press.physicalButton = button;
      event = press;
    } else {
      event = [NSEvent
          mouseEventWithType:type
                    location:point
               modifierFlags:(NSEventModifierFlags)modifiers
                   timestamp:(uptime_ns > 0
                                  ? (double)uptime_ns / 1e9
                                  : NSProcessInfo.processInfo.systemUptime)
                windowNumber:view.window.windowNumber
                     context:nil
                 eventNumber:1
                  clickCount:1
                    pressure:0.5];
    }
    Method method =
        class_getClassMethod(NSEvent.class, @selector(pressedMouseButtons));
    IMP previous = method_setImplementation(method, (IMP)pressed_buttons);
    @try {
      if (button == 1 && kind == 8)
        [view rightMouseDown:event];
      else if (button == 1 && kind == 9)
        [view rightMouseUp:event];
      else if (button == 2 && kind == 8)
        [view otherMouseDown:event];
      else if (button == 2 && kind == 9)
        [view otherMouseUp:event];
      else if (kind == 8)
        [view mouseDown:event];
      else if (kind == 9)
        [view mouseUp:event];
      else if (injected_buttons)
        [view mouseDragged:event];
      else
        [view mouseMoved:event];
    } @finally {
      method_setImplementation(method, previous);
      if (kind == 9)
        injected_buttons &= ~(1u << button);
    }
    return 0;
  }
}

int64_t rinzu_terminal_test_pointer(int64_t kind, double x, double y,
                                    int64_t button, int64_t modifiers,
                                    double dx, double dy, int64_t phase,
                                    int64_t momentum, int64_t precise) {
  return dispatch_pointer(surface(), kind, x, y, button, modifiers, dx, dy,
                          phase, momentum, precise, 0);
}

int64_t rinzu_terminal_test_panel_pointer(int64_t kind, double x, double y,
                                          int64_t uptime_ns) {
  if (!NSThread.isMainThread)
    return -1;
  for (NSWindow *window in NSApp.windows) {
    NSView *view = surface_in(window.contentView, @"cell-ui");
    if (view && !view.hidden)
      return dispatch_pointer(view, kind, x, y, 0, 0, 0, kind == 11 ? 1.0 : 0,
                              0, 0, 0, uptime_ns);
  }
  return -1;
}

__attribute__((destructor)) static void release_test_pasteboard(void) {
  @autoreleasepool {
    [pasteboard_probe.target releaseGlobally];
    pasteboard_probe = nil;
    pasteboard_owner = nil;
    saved_pasteboard = nil;
  }
}

// Phase 6 uses the key window, since several terminals may be visible.
int64_t rinzu_terminal_test_workspace(int64_t operation, int64_t value,
                                      int64_t modifiers, const uint8_t *bytes,
                                      size_t length) {
  @autoreleasepool {
    if (![NSThread isMainThread] || length > 1024)
      return -1;
    if (operation == 3) {
      id<NSApplicationDelegate> delegate = NSApp.delegate;
      if (![delegate respondsToSelector:@selector
                     (applicationShouldHandleReopen:hasVisibleWindows:)])
        return -2;
      return [delegate applicationShouldHandleReopen:NSApp hasVisibleWindows:NO]
                 ? -3
                 : 0;
    }
    NSWindow *window = NSApp.keyWindow;
    if (operation == 2) {
      NSWindow *sheet = nil;
      for (NSWindow *candidate in NSApp.windows)
        if (candidate.attachedSheet) {
          sheet = candidate.attachedSheet;
          break;
        }
      if (!value)
        return sheet != nil;
      if (!sheet)
        return -4;
      NSMutableArray<NSView *> *views =
          [NSMutableArray arrayWithObject:sheet.contentView];
      while (views.count) {
        NSView *view = views.lastObject;
        [views removeLastObject];
        if ([view isKindOfClass:NSButton.class]) {
          NSButton *button = (NSButton *)view;
          if ((value == 1 && [button.title isEqualToString:@"Cancel"]) ||
              (value == 2 && ([button.title isEqualToString:@"Quit"] ||
                              [button.title hasPrefix:@"Close"]))) {
            [button performClick:nil];
            return 0;
          }
        }
        [views addObjectsFromArray:view.subviews];
      }
      return -5;
    }
    if (!window)
      return -6;
    if (operation == 4) {
      for (NSView *child in window.contentView.subviews) {
        if (![NSStringFromClass(child.class) isEqualToString:@"RZMacDivider"] ||
            child.frame.size.width > child.frame.size.height)
          continue;
        const NSRect rect = child.frame;
        NSPoint local = NSMakePoint(NSMidX(rect) + (double)value, NSMidY(rect));
        NSPoint point = [window.contentView convertPoint:local toView:nil];
        NSEvent *event =
            [NSEvent mouseEventWithType:NSEventTypeLeftMouseDragged
                               location:point
                          modifierFlags:0
                              timestamp:NSProcessInfo.processInfo.systemUptime
                           windowNumber:window.windowNumber
                                context:nil
                            eventNumber:0
                             clickCount:1
                               pressure:1.0];
        [child mouseDragged:event];
        return 0;
      }
      return -7;
    }
    if (operation == 0) {
      for (NSMenuItem *top in NSApp.mainMenu.itemArray)
        for (NSMenuItem *item in top.submenu.itemArray)
          if (item.tag == value)
            return [NSApp sendAction:item.action to:item.target from:item] ? 0
                                                                           : -8;
      return -9;
    }
    if (operation == 5) {
      [window performClose:nil];
      return 0;
    }
    NSString *text = [[NSString alloc] initWithBytes:bytes
                                              length:length
                                            encoding:NSUTF8StringEncoding];
    if (!text)
      return -10;
    NSEvent *key =
        [NSEvent keyEventWithType:NSEventTypeKeyDown
                               location:NSZeroPoint
                          modifierFlags:(NSEventModifierFlags)modifiers
                              timestamp:NSProcessInfo.processInfo.systemUptime
                           windowNumber:window.windowNumber
                                context:nil
                             characters:text
            charactersIgnoringModifiers:text
                              isARepeat:NO
                                keyCode:(unsigned short)value];
    [NSApp sendEvent:key];
    return 0;
  }
}
