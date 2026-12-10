define i32 @producer() {
entry:
  %v2 = add i32 1, 2
  ret i32 %v2
}

define i32 @main() {
entry:
  %v1 = add i32 1, %v2
  ret i32 %v1
}
