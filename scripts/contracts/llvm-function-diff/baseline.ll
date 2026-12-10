define i32 @same() {
entry:
  ret i32 1
}

define i32 @changed() {
entry:
  ret i32 2
}

define void @removed() {
entry:
  ret void
}
