import all_types.AllTypes;
import all_types.AllTypes.Look;
import all_types.AllTypes.Part;
import java.math.BigInteger;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;
import java.util.stream.IntStream;

/**
 * Calls every kind of function of all_types with boundary values, bad inputs, 100,000 calls and threads. Run it with
 * -Xms64m -Xmx64m -XX:+AlwaysPreTouch, so that a growing heap can't look like a leak.
 */
public class Check {
    static void check(boolean holds) {
        if (!holds) throw new AssertionError();
    }

    static void refused(Class<? extends RuntimeException> kind, Runnable call) {
        try {
            call.run();
        } catch (RuntimeException error) {
            if (kind.isInstance(error)) return;
            throw error;
        }
        throw new AssertionError("it wasn't refused");
    }

    static void refused(Runnable call) {
        refused(IllegalArgumentException.class, call);
    }

    static long resident() throws Exception {
        System.gc();
        return Long.parseLong(Files.readString(Path.of("/proc/self/statm")).split(" ")[1]) * 4;
    }

    static void work(int count) {
        for (int i = 0; i < count; i++) {
            AllTypes.SortOutResult it = AllTypes.sortOut(new int[] {i, -i}, true);
            check(it.item0()[0] == i && it.item0()[1] == -i && it.item1().equals("good"));
            check(AllTypes.sameText("text " + i).equals("text " + i));
        }
    }

    public static void main(String[] args) throws Exception {
        check(AllTypes.PROVED == args[0].equals("PROVED"));
        BigInteger most = BigInteger.TWO.pow(64).subtract(BigInteger.ONE);
        check(AllTypes.echoU8(0) == 0 && AllTypes.echoU8(255) == 255);
        check(AllTypes.echoU16(65535) == 65535 && AllTypes.echoU32(4294967295L) == 4294967295L);
        check(AllTypes.echoU64(most).equals(most) && AllTypes.echoU64(BigInteger.ZERO).signum() == 0);
        check(AllTypes.echoUsize(Long.MAX_VALUE) == Long.MAX_VALUE);
        check(AllTypes.echoI8((byte) -128) == -128 && AllTypes.echoI16((short) -32768) == -32768);
        check(AllTypes.echoI32(Integer.MIN_VALUE) == Integer.MIN_VALUE && AllTypes.echoI64(Long.MIN_VALUE) == Long.MIN_VALUE);
        check(AllTypes.echoIsize(Long.MIN_VALUE) == Long.MIN_VALUE);
        for (int bad : new int[] {-1, 256}) refused(() -> AllTypes.echoU8(bad));
        for (int bad : new int[] {-1, 65536}) refused(() -> AllTypes.echoU16(bad));
        for (long bad : new long[] {-1, 1L << 32}) refused(() -> AllTypes.echoU32(bad));
        refused(() -> AllTypes.echoU64(most.add(BigInteger.ONE)));
        refused(() -> AllTypes.echoU64(BigInteger.ONE.negate()));
        refused(() -> AllTypes.echoUsize(-1));
        refused(NullPointerException.class, () -> AllTypes.echoU64(null));

        for (double it : new double[] {0, -0.0, 5e-324, Double.MAX_VALUE, Double.POSITIVE_INFINITY, Double.NaN, 0.1}) {
            check(Double.compare(AllTypes.echoF64(it), it) == 0);
        }
        check(AllTypes.echoF32(0.1f) == 0.1f && AllTypes.echoBool(true) && !AllTypes.echoBool(false));

        // More than the first try has room for.
        byte[] bytes = new byte[1000];
        for (int i = 0; i < bytes.length; i++) bytes[i] = (byte) i;
        check(Arrays.equals(AllTypes.copyU8(bytes), bytes) && Arrays.equals(AllTypes.copyI8(bytes), bytes));
        int[] shorts = IntStream.range(64536, 65536).toArray();
        check(Arrays.equals(AllTypes.copyU16(shorts), shorts));
        long[] ints = Arrays.stream(shorts).mapToLong(it -> 4294967295L - it).toArray();
        check(Arrays.equals(AllTypes.copyU32(ints), ints) && Arrays.equals(AllTypes.copyUsize(ints), ints));
        check(Arrays.equals(AllTypes.copyI64(ints), ints) && Arrays.equals(AllTypes.copyIsize(ints), ints));
        check(Arrays.equals(AllTypes.copyI32(shorts), shorts));
        check(Arrays.equals(AllTypes.copyI16(new short[] {-32768, 32767}), new short[] {-32768, 32767}));
        check(Arrays.equals(AllTypes.copyU64(new BigInteger[] {most, BigInteger.ONE}), new BigInteger[] {most, BigInteger.ONE}));
        check(Arrays.equals(AllTypes.copyF64(new double[] {0.1, Double.NaN}), new double[] {0.1, Double.NaN}));
        check(Arrays.equals(AllTypes.copyF32(new float[] {0.1f}), new float[] {0.1f}) && AllTypes.copyU8(new byte[0]).length == 0);
        refused(() -> AllTypes.copyU16(new int[] {1, -1}));
        refused(() -> AllTypes.copyU32(new long[] {1L << 32}));
        refused(() -> AllTypes.copyUsize(new long[] {-1}));
        refused(NullPointerException.class, () -> AllTypes.copyU8(null));

        for (String it : List.of("", "h\u00e9llo \0 \ud83d\ude00", "x".repeat(5000))) check(AllTypes.sameText(it).equals(it));
        refused(() -> AllTypes.sameText("\ud800"));
        check(AllTypes.sizes("h\u00e9llo", new int[] {1, 2, 3}).equals(new AllTypes.SizesResult(6, 3)));
        try {
            AllTypes.sortOut(new int[] {3, -4}, false);
            throw new AssertionError();
        } catch (AllTypes.Rejected error) {
            AllTypes.SortOutError it = (AllTypes.SortOutError) error.error();
            check(!it.item0() && Arrays.equals(it.item1(), new int[] {3, -4}));
        }
        AllTypes.onlyPositive(1);
        refused(AllTypes.Rejected.class, () -> AllTypes.onlyPositive(0));
        check(AllTypes.finite(2.5).orElseThrow() == 2.5 && AllTypes.finite(Double.NaN).isEmpty());
        check(AllTypes.delete(1, 2, 3) == 2 && AllTypes.mustNotBeZero(9) == 9);
        AllTypes.nothing();
        AllTypes.Description made = AllTypes.describe(new Part(Look.Bright, 1.5, (short) -32768), Look.Plain, "note");
        check(made.look() == Look.Plain && made.offset() == -32768 && made.words().equals("note") && made.weights()[0] == 1.5);
        refused(NullPointerException.class, () -> AllTypes.describe(null, Look.Plain, "note"));

        work(200_000);
        long before = resident();
        work(100_000);
        long grown = resident() - before;
        check(grown < 16_000);
        for (int round = 0; round < 50; round++) {   // threads that end give their memory back
            Thread[] threads = new Thread[8];
            boolean[] done = new boolean[8];
            for (int i = 0; i < 8; i++) {
                int index = i;
                threads[i] = new Thread(() -> {
                    work(100);
                    done[index] = true;
                });
                threads[i].start();
            }
            for (int i = 0; i < 8; i++) {
                threads[i].join();
                check(done[i]);
            }
        }
        check(resident() - before < 32_000);
        System.out.println("java ok, " + grown + " KiB more after 100,000 loops, " + (resident() - before) + " KiB after 400 threads");
    }
}
