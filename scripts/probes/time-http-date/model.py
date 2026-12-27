"""Prints what verify.slg has to print, computed with the calendar of Python."""
import datetime

EPOCH = datetime.datetime(1970, 1, 1)
LOW, HIGH = -62_135_596_800_000, 253_402_300_799_999


def line(millis):
    if not LOW <= millis <= HIGH:
        return f"{millis} out of range {'-' * 31}"
    at = EPOCH + datetime.timedelta(seconds=millis // 1000)
    day = "Mon Tue Wed Thu Fri Sat Sun".split()[at.weekday()]
    month = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[at.month - 1]
    return f"{millis} 29 {day}, {at.day:02} {month} {at.year:04} {at:%H:%M:%S} GMT--"


chosen = [784_111_777_000, 0, -1, 999, 1_000, LOW, LOW - 1, HIGH, HIGH + 1, 951_782_399_999, 951_782_400_000, 951_868_800_000,
          -2_203_891_200_000, 4_107_542_400_000]
for value in chosen + [LOW + 394_421_987_654 * index for index in range(800)]:
    print(line(value))
print("too short")
print("-" * 28)
