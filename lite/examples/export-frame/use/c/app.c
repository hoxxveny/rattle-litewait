#include <stdio.h>
#include <string.h>

#include "sensor_frame.h"

static const char *const KINDS[] = {"Reading", "Alarm", "Heartbeat"};
static const char *const PROBLEMS[] = {"TooShort", "WrongStart", "UnknownKind", "WrongCheck"};

static void show_refused(const uint8_t *bytes, size_t size) {
    uint8_t payload[64];
    sensor_frame_parse_result it = sensor_frame_parse(bytes, size, payload, sizeof payload);
    if (it.status == RATTLE_OTHER) printf("refused: %s\n", PROBLEMS[it.error]);
}

int main(void) {
    puts(sensor_frame_is_proved() ? "PROVED" : "UNPROVED");

    uint8_t wire[64] = {0}, payload[64];
    sensor_frame_build_result built = sensor_frame_build(SENSOR_FRAME_KIND_ALARM, (const uint8_t[]){7, 8, 9}, 3, wire, sizeof wire);
    if (built.status != RATTLE_OK) return 1;
    size_t size = built.value_len;
    for (size_t i = 0; i < size; i++) printf("%02x", wire[i]);

    /* The rest of `wire` stands for the frames after this one. */
    sensor_frame_parse_result frame = sensor_frame_parse(wire, sizeof wire, payload, sizeof payload);
    if (frame.status != RATTLE_OK) return 1;
    printf("\n%s [", KINDS[frame.value_kind]);
    for (size_t i = 0; i < frame.value_payload_len; i++) printf("%s%d", i ? ", " : "", payload[i]);
    printf("] %zu\n", frame.value_size);

    show_refused(NULL, 0);
    show_refused((const uint8_t *)"hello", 5);
    show_refused(wire, size - 1);
    wire[size - 1] = 0;
    show_refused(wire, size);
    return 0;
}
