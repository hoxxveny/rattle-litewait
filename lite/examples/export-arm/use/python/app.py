import arm_limits
from arm_limits import Limits

print("PROVED" if arm_limits.PROVED else "UNPROVED")
limits = Limits(low=100, high=900, max_step=150)

# Whatever the target is, the joint slows down and stops at its limit.
now, path = 500, [500]
while (after := arm_limits.next_position(limits, now, 4_000_000_000)) != now:
    now = after
    path.append(now)
print(path)
print(arm_limits.all_inside(limits, path), arm_limits.all_inside(limits, [100, 901]))
print(arm_limits.next_position(limits, 99, 500))   # it starts outside, so there is no safe step

try:
    arm_limits.next_position(limits, -1, 500)
except OverflowError as error:
    print("refused:", error)
