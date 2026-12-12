// Independent AppKit destination for diagnosing source-to-target drag delivery.
#import <AppKit/AppKit.h>
#import <stdio.h>

@interface TargetView : NSView
@end
@implementation TargetView
- (NSDragOperation)draggingEntered:(id<NSDraggingInfo>)sender {
    (void)sender;
    puts("entered");
    fflush(stdout);
    return NSDragOperationCopy;
}
- (NSDragOperation)draggingUpdated:(id<NSDraggingInfo>)sender {
    (void)sender;
    return NSDragOperationCopy;
}
- (BOOL)performDragOperation:(id<NSDraggingInfo>)sender {
    (void)sender;
    return YES;
}
@end

int main(void) {
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        NSRect frame = NSMakeRect(180, 160, 560, 380);
        NSWindow *window = [[NSWindow alloc] initWithContentRect:frame
            styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
            backing:NSBackingStoreBuffered defer:NO];
        [window setTitle:@"Bun Native AppKit Drag Control"];
        TargetView *view = [[TargetView alloc] initWithFrame:frame];
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
        [view registerForDraggedTypes:@[NSFilenamesPboardType]];
#pragma clang diagnostic pop
        [window setContentView:view];
        [window makeKeyAndOrderFront:nil];
        [app activateIgnoringOtherApps:YES];
        puts("ready");
        fflush(stdout);
        [app run];
    }
    return 0;
}
