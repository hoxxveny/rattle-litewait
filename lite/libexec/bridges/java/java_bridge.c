/* Lets a Rattle program call Java (rattle-litewait add java). UNPROVED: nothing checks this C, or the Java.
   It loads the libjvm of $JAVA_HOME, or of the `java` on your PATH, when the first call is made. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include "bridge_worker.h"

/* The JNI specification fixes the place of each function in the table, so building needs no jni.h. */
typedef void *ref;
typedef const void *const **env_t;
enum { FIND_CLASS = 6, EXCEPTION_OCCURRED = 15, EXCEPTION_CLEAR = 17, PUSH_FRAME = 19, POP_FRAME = 20, NEW_OBJECT = 28, GET_METHOD = 33,
       CALL_OBJECT = 34, GET_STATIC_METHOD = 113, CALL_STATIC_OBJECT = 114, NEW_STRING_UTF = 167, ARRAY_LENGTH = 171, NEW_BYTES = 176,
       GET_BYTES = 200, SET_BYTES = 208 };
#define JNI(result, place, ...) ((result (*)(env_t, ##__VA_ARGS__))(*env)[place])
#define FIND(name) JNI(ref, FIND_CLASS, const char *)(env, name)
#define METHOD(place, class, name, type) JNI(ref, place, ref, const char *, const char *)(env, class, name, type)

static env_t env;
static ref string_class, from_bytes, to_bytes, to_string, utf8_name;

static ref java_text(span text) {
    ref bytes = JNI(ref, NEW_BYTES, int32_t)(env, (int32_t)text.length);
    if (!bytes) return NULL;
    JNI(void, SET_BYTES, ref, int32_t, int32_t, const char *)(env, bytes, 0, (int32_t)text.length, text.text);
    return JNI(ref, NEW_OBJECT, ref, ref, ...)(env, string_class, from_bytes, bytes, utf8_name);
}

static answer c_text(ref text, int failed) {
    ref bytes = JNI(ref, CALL_OBJECT, ref, ref, ...)(env, text, to_bytes, utf8_name);
    if (!bytes) return SAY("Java couldn't convert the text");
    int32_t length = JNI(int32_t, ARRAY_LENGTH, ref)(env, bytes);
    char *copy = malloc((size_t)length + 1);
    if (!copy) abort();
    JNI(void, GET_BYTES, ref, int32_t, int32_t, char *)(env, bytes, 0, length, copy);
    copy[length] = 0;
    return (answer){ copy, (size_t)length, failed };
}

/* The pending exception as text, or NULL if there is none. */
static int thrown(answer *made) {
    ref error = JNI(ref, EXCEPTION_OCCURRED)(env);
    if (!error) return 0;
    JNI(void, EXCEPTION_CLEAR)(env);
    ref words = JNI(ref, CALL_OBJECT, ref, ref, ...)(env, error, to_string);
    if (JNI(ref, EXCEPTION_OCCURRED)(env)) { JNI(void, EXCEPTION_CLEAR)(env); words = NULL; }
    *made = words ? c_text(words, 1) : SAY("Java threw an exception that has no text");
    return 1;
}

static answer start(span classpath) {
    static char home[4096], library_path[4200];
    const char *given = getenv("JAVA_HOME");
    if (given && *given) {
        snprintf(home, sizeof home, "%s", given);
    } else {
        FILE *found = popen("readlink -f \"$(command -v java)\" 2>/dev/null", "r");
        if (!found || !fgets(home, sizeof home, found)) home[0] = 0;
        if (found) pclose(found);
        char *end = strstr(home, "/bin/java");
        if (!end) return SAY("there is no java on PATH, and JAVA_HOME isn't set. On Ubuntu, Debian or WSL: sudo apt install default-jdk");
        *end = 0;
    }
    snprintf(library_path, sizeof library_path, "%s/lib/server/libjvm.so", home);
    void *library = dlopen(library_path, RTLD_NOW | RTLD_GLOBAL);
    if (!library) return SAY("can't load lib/server/libjvm.so from Java's folder. Java 9 or newer is needed");
    int (*create)(void **, env_t *, void *) = dlsym(library, "JNI_CreateJavaVM");
    if (!create) return SAY("this libjvm.so has no JNI_CreateJavaVM");

    char *option = malloc(classpath.length + 32);
    if (!option) abort();
    sprintf(option, "-Djava.class.path=%.*s", (int)classpath.length, classpath.text);
    struct { char *text; void *extra; } options[] = { { option, NULL }, { "-Xrs", NULL } }; /* -Xrs: leave Ctrl-C alone */
    struct { int32_t version, count; void *options; uint8_t ignore; } settings = { 0x00090000, 2, options, 0 };
    void *machine;
    int code = create(&machine, &env, &settings);
    free(option);
    if (code) { env = NULL; return SAY("Java didn't start"); }

    string_class = FIND("java/lang/String");
    from_bytes = METHOD(GET_METHOD, string_class, "<init>", "([BLjava/lang/String;)V");
    to_bytes = METHOD(GET_METHOD, string_class, "getBytes", "(Ljava/lang/String;)[B");
    to_string = METHOD(GET_METHOD, FIND("java/lang/Object"), "toString", "()Ljava/lang/String;");
    utf8_name = JNI(ref, NEW_STRING_UTF, const char *)(env, "UTF-8");
    return make_answer("", 0, 0);
}

static answer serve(int kind, span class, span method, span argument) {
    answer made;
    if (kind == 1) return env ? SAY("Java has already started, so its class path is fixed") : start(class);
    if (!env) {
        made = start((span){ ".", 1 });
        if (made.failed) return made;
        free(made.text);
    }
    if (argument.length > INT32_MAX) return SAY("the argument is too long for Java");
    char *class_name = strndup(class.text, class.length), *method_name = strndup(method.text, method.length);
    if (!class_name || !method_name) abort();
    for (char *at = class_name; *at; at++) if (*at == '.') *at = '/';
    JNI(int32_t, PUSH_FRAME, int32_t)(env, 16);
    ref found = FIND(class_name), function = NULL, given = NULL, result = NULL;
    if (found) function = METHOD(GET_STATIC_METHOD, found, method_name, "(Ljava/lang/String;)Ljava/lang/String;");
    if (function) given = java_text(argument);
    if (given) result = JNI(ref, CALL_STATIC_OBJECT, ref, ref, ...)(env, found, function, given);
    if (!thrown(&made)) made = result ? c_text(result, 0) : SAY("the Java method returned null");
    JNI(ref, POP_FRAME, ref)(env, NULL);
    free(class_name);
    free(method_name);
    return made;
}

int64_t rattle_java_start(const char *p, size_t pl) { return ask(1, (span){ p, pl }, (span){ "", 0 }, (span){ "", 0 }); }
int64_t rattle_java_call(const char *c, size_t cl, const char *m, size_t ml, const char *a, size_t al) {
    return ask(0, (span){ c, cl }, (span){ m, ml }, (span){ a, al });
}
void rattle_java_fetch(char *to, size_t room) { fetch(to, room); }
