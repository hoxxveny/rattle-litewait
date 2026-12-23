/* Lets a Rattle program call Python (rattle-litewait add python). UNPROVED: nothing checks this C, or the Python.
   It loads the libpython of the `python3` on your PATH when the first call is made, so building needs no Python headers.
   A virtual environment works: activate it before running the program. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include "bridge_worker.h"

typedef void object;
static object *(*text_of)(const char *, ssize_t), *(*call)(object *, ...), *(*attribute)(object *, const char *), *(*add_module)(const char *);
static const char *(*utf8)(object *, ssize_t *);
static void (*release)(object *);
static int (*run)(const char *);
static object *helper;

/* Every exception, even SystemExit, comes back as text that starts with "1". */
static const char HELPER[] =
    "import importlib, json, sys\n"
    "def _rattle_plain(value):\n"
    "    if hasattr(value, 'tolist'): return value.tolist()\n"
    "    if isinstance(value, (set, frozenset)): return list(value)\n"
    "    raise TypeError(f'the result has a {type(value).__name__}, which JSON cannot hold')\n"
    "def _rattle_call(module, function, arguments):\n"
    "    try:\n"
    "        if module == '': sys.path[:0] = [p for p in function.split(':') if p not in sys.path]; return '0'\n"
    "        target = importlib.import_module(module)\n"
    "        for name in function.split('.'): target = getattr(target, name)\n"
    "        given = json.loads(arguments)\n"
    "        if isinstance(given, dict): result = target(**given)\n"
    "        elif isinstance(given, list): result = target(*given)\n"
    "        else: raise TypeError('the arguments have to be a JSON list or object')\n"
    "        text = json.dumps(result, default=_rattle_plain, ensure_ascii=False)\n"
    "        try: text.encode()\n"
    "        except UnicodeEncodeError: text = json.dumps(result, default=_rattle_plain)\n"
    "        return '0' + text\n"
    "    except BaseException as error:\n"
    "        try: words = str(error)\n"
    "        except BaseException: words = '(its text failed too)'\n"
    "        return ('1' + type(error).__name__ + ': ' + words).encode('utf-8', 'replace').decode()\n"
    "    finally:\n"
    "        try: sys.stdout.flush()\n"
    "        except Exception: pass\n";

static const char ASK[] =
    "python3 -c 'import sys, sysconfig, os, json\n"
    "v = sysconfig.get_config_var\n"
    "print(os.path.join(v(\"LIBDIR\") or \"\", v(\"INSTSONAME\") or \"\"))\n"
    "print(v(\"INSTSONAME\") or \"\")\n"
    "print(json.dumps([p for p in sys.path if p]))' 2>/dev/null";

static answer start(void) {
    static char path[4096], name[256], paths[65536], code[70000];
    FILE *found = popen(ASK, "r");
    int complete = found && fgets(path, sizeof path, found) && fgets(name, sizeof name, found) && fgets(paths, sizeof paths, found);
    if (found) pclose(found);
    if (!complete) return SAY("there is no python3 on PATH");
    path[strcspn(path, "\n")] = name[strcspn(name, "\n")] = 0;
    void *library = strstr(name, ".so") ? dlopen(path, RTLD_NOW | RTLD_GLOBAL) : NULL;
    if (!library && strstr(name, ".so")) library = dlopen(name, RTLD_NOW | RTLD_GLOBAL);
    if (!library) { /* Debian and Ubuntu link python3 statically, and pack the library apart. */
        static char ask[] = "python3 -c 'import sys; print(\"libpython%d.%d.so.1.0\" % sys.version_info[:2])' 2>/dev/null";
        FILE *version = popen(ask, "r");
        if (version && fgets(name, sizeof name, version)) { name[strcspn(name, "\n")] = 0; library = dlopen(name, RTLD_NOW | RTLD_GLOBAL); }
        if (version) pclose(version);
    }
    if (!library) return SAY("can't load Python's shared library. On Ubuntu, Debian or WSL: sudo apt install libpython3-dev");
    void (*initialize)(int) = dlsym(library, "Py_InitializeEx");
    text_of = dlsym(library, "PyUnicode_FromStringAndSize");
    call = dlsym(library, "PyObject_CallFunctionObjArgs");
    attribute = dlsym(library, "PyObject_GetAttrString");
    add_module = dlsym(library, "PyImport_AddModule");
    utf8 = dlsym(library, "PyUnicode_AsUTF8AndSize");
    release = dlsym(library, "Py_DecRef");
    run = dlsym(library, "PyRun_SimpleString");
    if (!initialize || !text_of || !call || !attribute || !add_module || !utf8 || !release || !run)
        return SAY("this Python lacks functions that the bridge needs");
    initialize(0); /* 0: leave the program's signals alone */
    /* The packages that the user's own python3 sees, such as those of a virtual environment. */
    snprintf(code, sizeof code, "import sys, json\nsys.path[:] = list(dict.fromkeys(%s + sys.path))\n", paths);
    if (run(code) || run(HELPER)) return SAY("Python didn't start");
    helper = attribute(add_module("__main__"), "_rattle_call");
    return helper ? make_answer("", 0, 0) : SAY("Python didn't start");
}

static answer serve(int kind, span module, span function, span arguments) {
    (void)kind;
    if (!helper) {
        answer began = start();
        if (began.failed) return began;
        free(began.text);
    }
    object *a = text_of(module.text, module.length), *b = text_of(function.text, function.length), *c = text_of(arguments.text, arguments.length);
    object *result = a && b && c ? call(helper, a, b, c, NULL) : NULL;
    ssize_t length = 0;
    const char *text = result ? utf8(result, &length) : NULL;
    answer made = text && length > 0 ? make_answer(text + 1, length - 1, *text != '0') : SAY("Python couldn't make the call");
    if (a) release(a);
    if (b) release(b);
    if (c) release(c);
    if (result) release(result);
    return made;
}

int64_t rattle_python_call(const char *m, size_t ml, const char *f, size_t fl, const char *a, size_t al) {
    return ask(0, (span){ m, ml }, (span){ f, fl }, (span){ a, al });
}
void rattle_python_fetch(char *to, size_t room) { fetch(to, room); }
