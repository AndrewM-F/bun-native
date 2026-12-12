#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>
#include <unistd.h>
#include <libproc.h>
#include <sys/proc_info.h>
#include <limits.h>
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
// Hosted-only observer. It records notification times and owned PID only;
// it does not read user text or claim anything about VoiceOver speech.
static pid_t watchedPid;
static uint64_t watchedStartSec, watchedStartUsec;
static char watchedImage[PATH_MAX];
static BOOL sameOwnedHost(void) {
  struct proc_bsdinfo info = {0}; char path[PROC_PIDPATHINFO_MAXSIZE], actual[PATH_MAX];
  return proc_pidinfo(watchedPid, PROC_PIDTBSDINFO, 0, &info, sizeof(info)) == (int)sizeof(info) &&
    info.pbi_pid == (uint32_t)watchedPid && info.pbi_ppid == (uint32_t)getppid() && info.pbi_uid == getuid() &&
    info.pbi_start_tvsec == watchedStartSec && info.pbi_start_tvusec == watchedStartUsec &&
    proc_pidpath(watchedPid, path, sizeof(path)) > 0 && realpath(path, actual) && !strcmp(actual, watchedImage);
}
static void focusChanged(AXObserverRef observer, AXUIElementRef element, CFStringRef notification, void *context) {
  (void)observer; (void)notification; (void)context;
  pid_t pid = 0;
  if (!sameOwnedHost() || AXUIElementGetPid(element, &pid) != kAXErrorSuccess || pid != watchedPid) return;
  NSDictionary *event = @{@"event": @"focused-ui-element-changed", @"pid": @(pid), @"wallMs": @((long long)(NSDate.date.timeIntervalSince1970 * 1000))};
  NSData *json = [NSJSONSerialization dataWithJSONObject:event options:0 error:NULL];
  if (json) { fwrite(json.bytes, 1, json.length, stdout); fputc('\n', stdout); fflush(stdout); }
}
static BOOL privateFile(NSString *path) {
  NSString *temp = NSProcessInfo.processInfo.environment[@"RUNNER_TEMP"].stringByResolvingSymlinksInPath;
  NSString *parent = path.stringByDeletingLastPathComponent.stringByResolvingSymlinksInPath;
  return path.isAbsolutePath && temp.length && [parent hasPrefix:[temp stringByAppendingString:@"/"]];
}
static int watchFocus(pid_t pid, NSString *ready, NSString *stop) {
  if (![NSProcessInfo.processInfo.environment[@"RUNNER_ENVIRONMENT"] isEqual:@"github-hosted"] ||
      ![NSProcessInfo.processInfo.environment[@"CI"] isEqual:@"true"] || !privateFile(ready) || !privateFile(stop)) return 2;
  struct proc_bsdinfo info = {0}; char path[PROC_PIDPATHINFO_MAXSIZE], actual[PATH_MAX], expected[PATH_MAX];
  NSString *host = NSProcessInfo.processInfo.environment[@"BUN_NATIVE_HOST"];
  if (!host || proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &info, sizeof(info)) != (int)sizeof(info) ||
      info.pbi_ppid != (uint32_t)getppid() || info.pbi_uid != getuid() ||
      proc_pidpath(pid, path, sizeof(path)) <= 0 || !realpath(path, actual) ||
      !realpath(host.fileSystemRepresentation, expected) || strcmp(actual, expected)) return 3;
  watchedPid = pid; watchedStartSec = info.pbi_start_tvsec; watchedStartUsec = info.pbi_start_tvusec;
  memcpy(watchedImage, expected, strlen(expected) + 1);
  AXObserverRef observer = NULL; AXUIElementRef app = AXUIElementCreateApplication(pid);
  AXError error = AXObserverCreate(pid, focusChanged, &observer);
  if (error == kAXErrorSuccess && app) error = AXObserverAddNotification(observer, app, kAXFocusedUIElementChangedNotification, NULL);
  NSDictionary *status = @{@"status": error == kAXErrorSuccess && app ? @"observing" : @"unavailable", @"axError": @(error), @"wallMs": @((long long)(NSDate.date.timeIntervalSince1970 * 1000))};
  NSData *encoded = [NSJSONSerialization dataWithJSONObject:status options:0 error:NULL];
  if (!encoded || ![encoded writeToFile:ready atomically:YES]) { if (observer) CFRelease(observer); if (app) CFRelease(app); return 4; }
  if (error != kAXErrorSuccess || !app) { if (observer) CFRelease(observer); if (app) CFRelease(app); return 0; }
  CFRunLoopAddSource(CFRunLoopGetCurrent(), AXObserverGetRunLoopSource(observer), kCFRunLoopDefaultMode);
  NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:45];
  while (deadline.timeIntervalSinceNow > 0 && ![[NSFileManager defaultManager] fileExistsAtPath:stop] && sameOwnedHost())
    CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.05, false);
  CFRunLoopRemoveSource(CFRunLoopGetCurrent(), AXObserverGetRunLoopSource(observer), kCFRunLoopDefaultMode);
  AXObserverRemoveNotification(observer, app, kAXFocusedUIElementChangedNotification);
  CFRelease(app); CFRelease(observer); return 0;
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
    [NSRunningApplication.currentApplication activateWithOptions:NSApplicationActivateAllWindows];
    if (NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier == getpid()) [timer invalidate];
  }];
  NSError *error = nil;
  NSString *pid = [NSString stringWithFormat:@"%d", getpid()];
  if (![pid writeToFile:self.readyPath atomically:YES encoding:NSUTF8StringEncoding error:&error]) { NSLog(@"%@", error); [NSApp terminate:nil]; }
}
@end
int main(int argc, const char *argv[]) {
  @autoreleasepool {
    if (argc == 5 && strcmp(argv[1], "--watch-focus") == 0) {
      return watchFocus((pid_t)atoi(argv[2]), [NSString stringWithUTF8String:argv[3]], [NSString stringWithUTF8String:argv[4]]);
    }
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
