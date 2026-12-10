define i32 @same() {
entry:
  ret i32 1
}

define i32 @changed() {
entry:
  ret i32 3
}

define void @added() {
entry:
  ret void
}
