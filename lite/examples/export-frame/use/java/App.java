import java.util.Arrays;
import java.util.HexFormat;
import sensor_frame.SensorFrame;
import sensor_frame.SensorFrame.Frame;
import sensor_frame.SensorFrame.Kind;

public class App {
    public static void main(String[] args) {
        System.out.println(SensorFrame.PROVED ? "PROVED" : "UNPROVED");

        byte[] wire = SensorFrame.build(Kind.Alarm, new byte[] {7, 8, 9}).orElseThrow();
        System.out.println(HexFormat.of().formatHex(wire));

        Frame frame = SensorFrame.parse(Arrays.copyOf(wire, wire.length + 14));
        System.out.println(frame.kind() + " " + Arrays.toString(frame.payload()) + " " + frame.size());

        byte[] cut = Arrays.copyOf(wire, wire.length - 1);
        for (byte[] bad : new byte[][] {{}, "hello".getBytes(), cut, Arrays.copyOf(cut, wire.length)}) {
            try {
                SensorFrame.parse(bad);
            } catch (SensorFrame.Rejected problem) {
                System.out.println("refused: " + problem.error());
            }
        }
    }
}
