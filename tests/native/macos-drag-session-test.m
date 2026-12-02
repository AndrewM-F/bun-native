// Exercise callback identity without starting a GUI session or synthesizing a drag.
#define main drag_source_entrypoint
#include "macos-drag-source.m"
#undef main
#include <assert.h>

int main(void) {
    @autoreleasepool {
        sessionLock = [NSObject new];
        ended = dispatch_semaphore_create(0);
        primaryHeight = 1000;
        NSObject *old = [NSObject new];
        NSObject *currentSession = [NSObject new];
        SourceView *view = [[SourceView alloc] initWithFrame:NSZeroRect];
        trackedSession = (NSDraggingSession *)currentSession;
        [view draggingSession:(NSDraggingSession *)old movedToPoint:NSMakePoint(30, 40)];
        assert(session_moves(NULL) == 0);
        [view draggingSession:(NSDraggingSession *)currentSession movedToPoint:NSMakePoint(30, 40)];
        assert(session_moves(NULL) == 1);
        [view draggingSession:(NSDraggingSession *)currentSession endedAtPoint:NSZeroPoint
                    operation:NSDragOperationNone];
        [view draggingSession:(NSDraggingSession *)currentSession movedToPoint:NSMakePoint(50, 60)];
        assert(session_moves(NULL) == 1);
    }
    return 0;
}
