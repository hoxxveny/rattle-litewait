# calls-java: a Rattle program that uses Java

**Unproved.** Rattle can't check Java, or the C bridge between them.

```sh
javac -d java java/com/example/Text.java
rattle-litewait run-native
```

It prints:

```text
shout: HÉLLO 🎉!
factorial of 30: 265252859812191058636308480000000
factorial of x failed: java.lang.NumberFormatException: For input string: "x"
a class that isn't there failed: java.lang.NoClassDefFoundError: com/example/Missing
```

To do this in your own project, run `rattle-litewait add java`. It adds `src/java.rt`, and the bridge in `c/`.

- `java::start("java:libs/some.jar")` sets the class path, once, before the first call.
- `java::call(class, method, text)` calls a `public static String method(String)`. An exception comes back as `Err`. To use any other
  Java library, write a small class with such a method, as `Text.java` does.
- It uses `$JAVA_HOME`, or the `java` on your PATH. Java 9 or newer has to be installed wherever the program runs.
- Calls run one at a time.
