use arm_limits::{all_inside, next_position, Limits};

fn main() {
    println!("{}", if arm_limits::is_proved() { "PROVED" } else { "UNPROVED" });
    let limits = Limits { low: 100, high: 900, max_step: 150 };

    // Whatever the target is, the joint slows down and stops at its limit.
    let mut path = vec![500];
    loop {
        let now = path[path.len() - 1];
        let after = next_position(limits, now, 4_000_000_000).expect("it starts inside");
        if after == now {
            break;
        }
        path.push(after);
    }
    println!("{path:?}");
    println!("{} {}", all_inside(limits, &path), all_inside(limits, &[100, 901]));
    println!("{:?}", next_position(limits, 99, 500)); // it starts outside, so there is no safe step
}
