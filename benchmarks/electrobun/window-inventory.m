// List only onscreen windows belonging to explicitly supplied owned processes.
#import <AppKit/AppKit.h>
#import <CoreGraphics/CoreGraphics.h>
#include <limits.h>
#include <math.h>
#include <stdlib.h>

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc < 2 || argc > 257) return 2;
        NSMutableSet<NSNumber *> *pids = [NSMutableSet set];
        for (int i = 1; i < argc; i++) {
            char *end = NULL;
            long value = strtol(argv[i], &end, 10);
            if (!end || *end || value < 1 || value > INT_MAX) return 2;
            [pids addObject:@(value)];
        }
        NSArray *windows = CFBridgingRelease(CGWindowListCopyWindowInfo(
            kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID));
        if (!windows) return 3;
        NSMutableArray *result = [NSMutableArray array];
        for (NSDictionary *item in windows) {
            NSNumber *owner = item[(__bridge NSString *)kCGWindowOwnerPID];
            if (![pids containsObject:owner] || [item[(__bridge NSString *)kCGWindowLayer] intValue] != 0
                || [item[(__bridge NSString *)kCGWindowAlpha] doubleValue] <= 0) continue;
            NSDictionary *bounds = item[(__bridge NSString *)kCGWindowBounds];
            NSNumber *number = item[(__bridge NSString *)kCGWindowNumber];
            if (!bounds || !number) return 4;
            CGRect frame = CGRectZero;
            if (!CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)bounds, &frame)) return 4;
            NSRect content = [NSWindow contentRectForFrameRect:NSMakeRect(0, 0, frame.size.width, frame.size.height)
                styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                    NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable];
            double top = frame.size.height - NSMaxY(content);
            if (!isfinite(top) || top < 0 || top >= frame.size.height) return 4;
            [result addObject:@{ @"pid": owner, @"id": number, @"bounds": bounds,
                @"contentTop": @(top),
                @"title": item[(__bridge NSString *)kCGWindowName] ?: NSNull.null }];
        }
        NSData *json = [NSJSONSerialization dataWithJSONObject:result options:0 error:NULL];
        if (!json) return 5;
        fwrite(json.bytes, 1, json.length, stdout);
        fputc('\n', stdout);
    }
    return 0;
}
