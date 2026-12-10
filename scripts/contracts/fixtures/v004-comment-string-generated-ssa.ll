@message = private constant [6 x i8] c"%v999\00"

define i32 @main() {
entry:
  ; %v999 is explanatory text, not an SSA use.
  %v1 = add i32 1, 2
  ret i32 %v1
}
