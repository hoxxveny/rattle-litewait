#include "helpers.h"

int64_t add_scaled(int a, int b, int scale) {
    return ((int64_t)a + b) * scale;
}

/* Rattle passes `&mut [u32]` as these two parameters. */
uint64_t fill_squares(uint32_t *numbers, size_t length) {
    uint64_t total = 0;
    for (size_t i = 0; i < length; i++) {
        numbers[i] = (uint32_t)(i * i);
        total += numbers[i];
    }
    return total;
}

int count_byte(const char *text, char wanted) {
    int count = 0;
    for (; *text; text++) count += *text == wanted;
    return count;
}
