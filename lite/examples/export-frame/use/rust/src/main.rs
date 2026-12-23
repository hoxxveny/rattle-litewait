use sensor_frame::{build, parse, Kind};

fn main() {
    println!("{}", if sensor_frame::is_proved() { "PROVED" } else { "UNPROVED" });

    let wire = build(Kind::Alarm, &[7, 8, 9]).expect("it is short");
    println!("{}", wire.iter().map(|byte| format!("{byte:02x}")).collect::<String>());

    let frame = parse(&[&wire, &b"the next frame"[..]].concat()).expect("it is a frame");
    println!("{:?} {:?} {}", frame.kind, frame.payload, frame.size);

    let cut = &wire[..wire.len() - 1];
    for bad in [&b""[..], b"hello", cut, &[cut, &[0]].concat()] {
        if let Err(problem) = parse(bad) {
            println!("refused: {problem:?}");
        }
    }
}
