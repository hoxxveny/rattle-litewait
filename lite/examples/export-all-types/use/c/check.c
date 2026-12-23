/* Calls all_types as C does, with boundary values, too little room, bad numbers, 100,000 calls, threads and signals. It is
   also C++. */
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

#include "all_types.h"

#define CHECK(holds) \
    do { \
        if (!(holds)) { \
            fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #holds); \
            exit(1); \
        } \
    } while (0)

static long resident(void) {
    long size = 0, pages = 0;
    FILE *file = fopen("/proc/self/statm", "r");
    CHECK(file && fscanf(file, "%ld %ld", &size, &pages) == 2);
    fclose(file);
    return pages * 4;
}

static void work(int count) {
    for (int i = 0; i < count; i++) {
        int32_t numbers[2] = {i, -i}, back[2], error[2];
        char text[32], word[8];
        all_types_sort_out_result it = all_types_sort_out(numbers, 2, true, back, 2, word, 8, error, 2);
        CHECK(it.status == RATTLE_OK && it.value_0_len == 2 && back[0] == i && back[1] == -i && it.value_1_len == 4 && !memcmp(word, "good", 4));
        size_t size = (size_t)snprintf(text, sizeof text, "text %d", i);
        char same[32];
        all_types_same_text_result said = all_types_same_text(text, size, same, sizeof same);
        CHECK(said.status == RATTLE_OK && said.value_len == size && !memcmp(text, same, size));
    }
}

/* Overwrites the stack below whatever it interrupts, as an app's own signal handlers do. */
static volatile sig_atomic_t signals;
static void interrupt(int number) {
    volatile char stack[2048];
    for (size_t i = 0; i < sizeof stack; i++) stack[i] = (char)number;
    signals++;
}

static void *thread(void *unused) {
    work(50);
    return unused;
}

int main(int argc, char **argv) {
    CHECK(argc == 2 && all_types_is_proved() == !strcmp(argv[1], "PROVED"));
    CHECK(all_types_echo_u8(255) == 255 && all_types_echo_u64(UINT64_MAX) == UINT64_MAX && all_types_echo_i64(INT64_MIN) == INT64_MIN);
    CHECK(all_types_echo_i8(-128) == -128 && all_types_echo_i16(-32768) == -32768 && all_types_echo_usize(SIZE_MAX) == SIZE_MAX);
    CHECK(all_types_echo_f64(0.1) == 0.1 && isnan(all_types_echo_f64(NAN)) && all_types_echo_f32(0.1f) == 0.1f);
    CHECK(all_types_echo_bool(true) && !all_types_echo_bool(false));

    /* Too little room: nothing past the room changes, and the length says what it needs. */
    uint8_t given[5] = {1, 2, 3, 4, 5}, room[8];
    memset(room, 0xEE, sizeof room);
    all_types_copy_u8_result it = all_types_copy_u8(given, 5, room, 4);
    CHECK(it.status == RATTLE_NO_ROOM && it.value_len == 5 && room[0] == 0xEE && room[4] == 0xEE);
    it = all_types_copy_u8(given, 5, room, 5);
    CHECK(it.status == RATTLE_OK && it.value_len == 5 && !memcmp(room, given, 5) && room[5] == 0xEE);
    it = all_types_copy_u8(NULL, 0, NULL, 0);
    CHECK(it.status == RATTLE_OK && it.value_len == 0);

    /* Bytes that aren't text, and a number for no variant. */
    char text[8];
    double weights[2];
    CHECK(all_types_same_text("\xff", 1, text, 8).status == RATTLE_NOT_TEXT);
    CHECK(all_types_describe(2, 1.5, 0, 0, "", 0, text, 8, weights, 2).status == RATTLE_NO_VARIANT);
    CHECK(all_types_describe(0, 1.5, 0, 4000000000u, "", 0, text, 8, weights, 2).status == RATTLE_NO_VARIANT);
    all_types_describe_result made = all_types_describe(ALL_TYPES_LOOK_BRIGHT, 1.5, -32768, ALL_TYPES_LOOK_PLAIN, "note", 4, text, 8, weights, 2);
    CHECK(made.status == RATTLE_OK && made.value_look == ALL_TYPES_LOOK_PLAIN && made.value_offset == -32768);
    CHECK(made.value_words_len == 4 && !memcmp(text, "note", 4) && made.value_weights_len == 1 && weights[0] == 1.5);
    CHECK(all_types_finite(NAN).status == RATTLE_OTHER && all_types_finite(2.5).value == 2.5);
    CHECK(all_types_only_positive(0, NULL, 0).status == RATTLE_NO_ROOM);

    work(5000);
    long before = resident();
    work(100000);
    long grown = resident() - before;
    CHECK(grown < 1000);
    for (int round = 0; round < 100; round++) {
        pthread_t threads[8];
        for (int i = 0; i < 8; i++) CHECK(!pthread_create(&threads[i], NULL, thread, NULL));
        for (int i = 0; i < 8; i++) pthread_join(threads[i], NULL);
    }
    long after = resident() - before;
    CHECK(after < 4000);

    struct itimerval often = {{0, 50}, {0, 50}}, never = {{0, 0}, {0, 0}};
    signal(SIGALRM, interrupt);
    setitimer(ITIMER_REAL, &often, NULL);
    work(100000);
    setitimer(ITIMER_REAL, &never, NULL);
    CHECK(signals > 100);
    printf("c ok, %ld KiB more after 100,000 loops, %ld KiB after 800 threads, %d signals\n", grown, after, (int)signals);
    return 0;
}
