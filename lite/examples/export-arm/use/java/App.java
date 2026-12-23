import arm_limits.ArmLimits;
import arm_limits.ArmLimits.Limits;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;

public class App {
    public static void main(String[] args) {
        System.out.println(ArmLimits.PROVED ? "PROVED" : "UNPROVED");
        Limits limits = new Limits(100, 900, 150);

        // Whatever the target is, the joint slows down and stops at its limit.
        List<Long> path = new ArrayList<>(List.of(500L));
        for (;;) {
            long now = path.get(path.size() - 1);
            long after = ArmLimits.nextPosition(limits, now, 4_000_000_000L).orElseThrow();
            if (after == now) break;
            path.add(after);
        }
        System.out.println(path);
        long[] readings = path.stream().mapToLong(Long::longValue).toArray();
        System.out.println(ArmLimits.allInside(limits, readings) + " " + ArmLimits.allInside(limits, new long[] {100, 901}));
        Optional<Long> outside = ArmLimits.nextPosition(limits, 99, 500);   // it starts outside, so there is no safe step
        System.out.println(outside);

        try {
            ArmLimits.nextPosition(limits, -1, 500);
        } catch (IllegalArgumentException error) {
            System.out.println("refused: " + error.getMessage());
        }
    }
}
