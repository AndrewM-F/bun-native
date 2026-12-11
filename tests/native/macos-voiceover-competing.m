#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>
#include <unistd.h>
#include <stdlib.h>
#include <string.h>

static id attribute(AXUIElementRef element, CFStringRef name) {
  if (!element) return [NSNull null];
  CFTypeRef value = NULL;
  if (AXUIElementCopyAttributeValue(element, name, &value) != kAXErrorSuccess || !value) return [NSNull null];
  CFTypeID type = CFGetTypeID(value);
  if (type == CFStringGetTypeID() || type == CFNumberGetTypeID() || type == CFBooleanGetTypeID()) return CFBridgingRelease(value);
  CFRelease(value);
  return [NSNull null];
}
static NSDictionary *elementInfo(AXUIElementRef element, BOOL includeValue) {
  if (!element) return @{};
  NSMutableDictionary *result = [@{ @"role": attribute(element, kAXRoleAttribute), @"title": attribute(element, kAXTitleAttribute) } mutableCopy];
  if (includeValue) result[@"value"] = attribute(element, kAXValueAttribute);
  CFTypeRef raw = NULL;
  CGPoint p; CGSize z;
  if (AXUIElementCopyAttributeValue(element, kAXPositionAttribute, &raw) == kAXErrorSuccess && raw) {
    if (CFGetTypeID(raw) == AXValueGetTypeID() && AXValueGetValue((AXValueRef)raw, kAXValueCGPointType, &p)) result[@"position"] = @[@(p.x), @(p.y)];
    CFRelease(raw); raw = NULL;
  }
  if (AXUIElementCopyAttributeValue(element, kAXSizeAttribute, &raw) == kAXErrorSuccess && raw) {
    if (CFGetTypeID(raw) == AXValueGetTypeID() && AXValueGetValue((AXValueRef)raw, kAXValueCGSizeType, &z)) result[@"size"] = @[@(z.width), @(z.height)];
    CFRelease(raw);
  }
  return result;
}
static NSDictionary *appInfo(pid_t pid) {
  if (pid <= 0) return @{};
  AXUIElementRef app = AXUIElementCreateApplication(pid);
  CFTypeRef window = NULL, element = NULL;
  AXError error = AXUIElementCopyAttributeValue(app, kAXFocusedUIElementAttribute, &element);
  AXUIElementCopyAttributeValue(app, kAXFocusedWindowAttribute, &window);
  NSDictionary *result = @{@"pid": @(pid), @"error": @(error), @"window": window && CFGetTypeID(window) == AXUIElementGetTypeID() ? elementInfo((AXUIElementRef)window, YES) : @{}, @"element": element && CFGetTypeID(element) == AXUIElementGetTypeID() ? elementInfo((AXUIElementRef)element, YES) : @{} };
  if (window) CFRelease(window);
  if (element) CFRelease(element);
  CFRelease(app);
  return result;
}
static NSDictionary *snapshot(pid_t requested, pid_t competitor) {
  AXUIElementRef system = AXUIElementCreateSystemWide();
  CFTypeRef rawApp = NULL, rawWindow = NULL, rawElement = NULL;
  AXError appError = AXUIElementCopyAttributeValue(system, kAXFocusedApplicationAttribute, &rawApp);
  pid_t focused = 0;
  if (rawApp && CFGetTypeID(rawApp) == AXUIElementGetTypeID()) {
    AXUIElementGetPid((AXUIElementRef)rawApp, &focused);
    AXUIElementCopyAttributeValue((AXUIElementRef)rawApp, kAXFocusedWindowAttribute, &rawWindow);
    AXUIElementCopyAttributeValue((AXUIElementRef)rawApp, kAXFocusedUIElementAttribute, &rawElement);
  }
  NSDictionary *answer = @{@"fixture": appInfo(requested), @"competitor": appInfo(competitor), @"frontmostPid": @(NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier), @"focusedPid": @(focused), @"focusedAppError": @(appError), @"window": rawWindow && CFGetTypeID(rawWindow) == AXUIElementGetTypeID() ? elementInfo((AXUIElementRef)rawWindow, NO) : @{}, @"element": rawElement && CFGetTypeID(rawElement) == AXUIElementGetTypeID() ? elementInfo((AXUIElementRef)rawElement, NO) : @{} };
  if (rawElement) CFRelease(rawElement);
  if (rawWindow) CFRelease(rawWindow);
  if (rawApp) CFRelease(rawApp);
  CFRelease(system);
  return answer;
}
@interface Control : NSObject <NSApplicationDelegate>
@property(nonatomic, strong) NSWindow *window;
@property(nonatomic, copy) NSString *readyPath;
@property(nonatomic, copy) NSString *activationPath;
@end
@implementation Control
- (void)applicationDidFinishLaunching:(NSNotification *)notification {
  (void)notification;
  self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(80,80,440,120) styleMask:(NSWindowStyleMaskTitled|NSWindowStyleMaskClosable) backing:NSBackingStoreBuffered defer:NO];
  self.window.title = @"Bun Native competing VoiceOver control";
  NSTextField *field = [[NSTextField alloc] initWithFrame:NSMakeRect(20,40,400,32)];
  field.stringValue = @"competing sentinel";
  [self.window.contentView addSubview:field];
  [self.window makeKeyAndOrderFront:nil];
  [self.window makeFirstResponder:field];
  [NSRunningApplication.currentApplication activateWithOptions:NSApplicationActivateAllWindows];
  // Activate from inside the owned app after the fixture requests it. The
  // external oracle still independently verifies the frontmost PID.
  NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:20];
  [NSTimer scheduledTimerWithTimeInterval:0.1 repeats:YES block:^(NSTimer *timer) {
    if (deadline.timeIntervalSinceNow < 0) { [timer invalidate]; return; }
    if (![[NSFileManager defaultManager] fileExistsAtPath:self.activationPath]) return;
    [self.window makeKeyAndOrderFront:nil];
    [NSRunningApplication.currentApplication activateWithOptions:NSApplicationActivateAllWindows | NSApplicationActivateIgnoringOtherApps];
    if (NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier == getpid()) [timer invalidate];
  }];
  NSError *error = nil;
  NSString *pid = [NSString stringWithFormat:@"%d", getpid()];
  if (![pid writeToFile:self.readyPath atomically:YES encoding:NSUTF8StringEncoding error:&error]) { NSLog(@"%@", error); [NSApp terminate:nil]; }
}
@end
int main(int argc, const char *argv[]) {
  @autoreleasepool {
    if (argc == 4 && strcmp(argv[1], "--snapshot") == 0) {
      NSDictionary *data = snapshot((pid_t)atoi(argv[2]), (pid_t)atoi(argv[3]));
      NSData *json = [NSJSONSerialization dataWithJSONObject:data options:0 error:NULL];
      if (!json) return 1;
      fwrite(json.bytes, 1, json.length, stdout); fputc('\n', stdout); return 0;
    }
    if (argc != 3) return 2;
    [NSApplication sharedApplication];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    __attribute__((objc_precise_lifetime)) Control *delegate = [Control new]; delegate.readyPath = [NSString stringWithUTF8String:argv[1]]; delegate.activationPath = [NSString stringWithUTF8String:argv[2]];
    NSApp.delegate = delegate;
    [NSApp run];
    return 0;
  }
}
