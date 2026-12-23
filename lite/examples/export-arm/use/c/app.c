#include <stdio.h>

#include "arm_limits.h"

int main(void) {
    puts(arm_limits_is_proved() ? "PROVED" : "UNPROVED");

    /* Whatever the target is, the joint slows down and stops at its limit. */
    uint32_t path[16] = {500};
    size_t count = 1;
    for (;;) {
        arm_limits_next_position_result after = arm_limits_next_position(100, 900, 150, path[count - 1], 4000000000);
        if (after.status != RATTLE_OK) return 1;
        if (after.value == path[count - 1] || count == 16) break;
        path[count++] = after.value;
    }
    for (size_t i = 0; i < count; i++) printf("%s%u", i ? " " : "", path[i]);
    const uint32_t outside[] = {100, 901};
    printf("\n%d %d\n", arm_limits_all_inside(100, 900, 150, path, count), arm_limits_all_inside(100, 900, 150, outside, 2));

    /* It starts outside, so there is no safe step. */
    puts(arm_limits_next_position(100, 900, 150, 99, 500).status == RATTLE_OTHER ? "None" : "moved");
    return 0;
}
