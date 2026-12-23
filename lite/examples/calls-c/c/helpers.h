#ifndef HELPERS_H
#define HELPERS_H

#include <stddef.h>
#include <stdint.h>

int64_t add_scaled(int a, int b, int scale);
uint64_t fill_squares(uint32_t *numbers, size_t length);
int count_byte(const char *text, char wanted);

#endif
