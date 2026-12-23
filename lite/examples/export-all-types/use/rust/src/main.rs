//! Calls every function of all_types with boundary values, 100,000 calls and threads. Rust's own types refuse the rest.
use all_types::*;

fn resident() -> usize {
    let text = std::fs::read_to_string("/proc/self/statm").unwrap();
    text.split(' ').nth(1).unwrap().parse::<usize>().unwrap() * 4
}

fn work(count: i32) {
    for i in 0..count {
        assert_eq!(sort_out(&[i, -i], true), Ok((vec![i, -i], "good".to_string())));
        let text = format!("text {i}");
        assert_eq!(same_text(&text), text);
    }
}

macro_rules! numbers {
    ($($kind:ident $echo:ident $copy:ident;)*) => {
        $(
            assert_eq!([$echo($kind::MIN), $echo($kind::MAX)], [$kind::MIN, $kind::MAX]);
            let values = [$kind::MIN, $kind::MAX].repeat(400); // more than the first try has room for
            assert_eq!($copy(&values), values);
            assert_eq!($copy(&[]), []);
        )*
    };
}

fn main() {
    assert_eq!(is_proved(), std::env::args().nth(1).unwrap() == "PROVED");
    numbers! {
        u8 echo_u8 copy_u8; u16 echo_u16 copy_u16; u32 echo_u32 copy_u32; u64 echo_u64 copy_u64; usize echo_usize copy_usize;
        i8 echo_i8 copy_i8; i16 echo_i16 copy_i16; i32 echo_i32 copy_i32; i64 echo_i64 copy_i64; isize echo_isize copy_isize;
        f32 echo_f32 copy_f32; f64 echo_f64 copy_f64;
    }
    assert!(echo_f64(f64::NAN).is_nan() && echo_f64(-0.0).is_sign_negative() && echo_bool(true) && !echo_bool(false));
    for text in ["", "héllo \0 😀", &"x".repeat(5000)] {
        assert_eq!(same_text(text), text);
    }
    assert_eq!(sizes("héllo", &[1, 2, 3]), (6, 3));
    assert_eq!(sort_out(&[3, -4], false), Err((false, vec![3, -4])));
    assert_eq!(only_positive(1), Ok(()));
    assert!(only_positive(0).is_err());
    assert_eq!((finite(2.5), finite(f64::NAN)), (Some(2.5), None));
    assert_eq!((delete(1, 2, 3), must_not_be_zero(9)), (2, 9));
    nothing();
    let part = Part { look: Look::Bright, weight: 1.5, offset: i16::MIN };
    let made = Description { look: Look::Plain, offset: i16::MIN, words: "note".into(), weights: vec![1.5] };
    assert_eq!(describe(&part, Look::Plain, "note"), made);

    work(5000);
    let before = resident();
    work(100_000);
    let grown = resident().saturating_sub(before);
    assert!(grown < 2000, "100,000 calls left {grown} KiB");
    for _ in 0..100 {
        // Threads that end give their memory back.
        let threads: Vec<_> = (0..8).map(|_| std::thread::spawn(|| work(50))).collect();
        threads.into_iter().for_each(|it| it.join().unwrap());
    }
    let after = resident().saturating_sub(before);
    assert!(after < 8000, "800 threads left {after} KiB");

    println!("rust ok, {grown} KiB more after 100,000 loops, {after} KiB after 800 threads");
}
