#include "macos-drag-tracking.h"
#include <assert.h>

int main(void) {
    // A position from the prior session must not satisfy the new one.
    assert(drag_move_floor(38, 38, 362, 356, 362, 356) == 38);
    // A move in this session can already have reached the target.
    assert(drag_move_floor(39, 38, 362, 356, 362, 356) == 38);
    // A new session move elsewhere does not satisfy the target.
    assert(drag_move_floor(39, 38, 48, 184, 362, 356) == 39);
    // Repeated moves within an active session preserve the existing behavior.
    assert(drag_move_floor(39, 0, 362, 356, 362, 356) == 38);
    return 0;
}
