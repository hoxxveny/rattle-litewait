/* Shared by the Python and Java bridges: one thread of our own does all the calls. Rattle's stacks promise C only
   100 KiB, and an interpreter needs far more, so this thread has 64 MiB (of address space, not of memory). */
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct { const char *text; size_t length; } span;
typedef struct { char *text; size_t length; int failed; } answer;

static answer make_answer(const char *text, size_t length, int failed) {
    answer made = { malloc(length + 1), length, failed };
    if (!made.text) abort();
    memcpy(made.text, text, length);
    made.text[length] = 0;
    return made;
}
#define SAY(words) make_answer(words, strlen(words), 1)

/* Each bridge defines this. It runs on the worker thread only. */
static answer serve(int kind, span a, span b, span c);

static pthread_mutex_t turn = PTHREAD_MUTEX_INITIALIZER, lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t changed = PTHREAD_COND_INITIALIZER;
static enum { IDLE, ASKED, ANSWERED } state;
static struct { int kind; span a, b, c; } request;
static answer reply;
static int started;

static void *work(void *unused) {
    (void)unused;
    pthread_mutex_lock(&lock);
    for (;;) {
        while (state != ASKED) pthread_cond_wait(&changed, &lock);
        pthread_mutex_unlock(&lock);
        answer made = serve(request.kind, request.a, request.b, request.c);
        pthread_mutex_lock(&lock);
        reply = made;
        state = ANSWERED;
        pthread_cond_broadcast(&changed);
    }
    return NULL;
}

static _Thread_local answer kept; /* the caller's last answer, until it fetches it */

/* Asks the worker, and waits. Returns the answer's length, or -1 - length if the call failed. */
static int64_t ask(int kind, span a, span b, span c) {
    answer made;
    pthread_mutex_lock(&turn); /* one caller at a time */
    pthread_mutex_lock(&lock);
    if (!started) {
        pthread_attr_t settings;
        pthread_t thread;
        pthread_attr_init(&settings);
        pthread_attr_setstacksize(&settings, (size_t)64 << 20);
        pthread_attr_setdetachstate(&settings, PTHREAD_CREATE_DETACHED);
        started = !pthread_create(&thread, &settings, work, NULL);
        pthread_attr_destroy(&settings);
    }
    if (!started) {
        made = SAY("can't start a thread for the bridge");
    } else {
        request.kind = kind; request.a = a; request.b = b; request.c = c;
        state = ASKED;
        pthread_cond_broadcast(&changed);
        while (state != ANSWERED) pthread_cond_wait(&changed, &lock);
        made = reply;
        state = IDLE;
    }
    pthread_mutex_unlock(&lock);
    pthread_mutex_unlock(&turn);
    free(kept.text);
    kept = made;
    return made.failed ? -1 - (int64_t)made.length : (int64_t)made.length;
}

/* Copies the caller's last answer to its buffer. */
static void fetch(char *to, size_t room) {
    if (kept.text) memcpy(to, kept.text, kept.length < room ? kept.length : room);
    free(kept.text);
    memset(&kept, 0, sizeof kept);
}
