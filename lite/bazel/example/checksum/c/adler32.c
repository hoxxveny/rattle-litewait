#include <stddef.h>
#include <stdint.h>

/* Rattle passes `&[u8]` as these two parameters. */
uint32_t adler32_of(const uint8_t *start, size_t length) {
    uint32_t a = 1, b = 0;
    for (size_t i = 0; i < length; i++) {
        a = (a + start[i]) % 65521;
        b = (b + a) % 65521;
    }
    return b << 16 | a;
}
