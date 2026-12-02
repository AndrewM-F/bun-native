// The count at drag start excludes positions reported by a previous session.
#pragma once
#include <math.h>

static inline long drag_move_floor(long before, long session_start, double previous_x,
                                   double previous_y, double target_x, double target_y) {
    if (before > session_start && fabs(previous_x - target_x) <= 2
        && fabs(previous_y - target_y) <= 2) return before - 1;
    return before;
}
