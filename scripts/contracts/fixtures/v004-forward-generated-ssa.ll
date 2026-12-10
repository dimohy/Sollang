define i32 @main(i1 %condition) {
entry:
  br i1 %condition, label %left, label %right
left:
  br label %join
right:
  %v2 = add i32 2, 3
  br label %join
join:
  %v1 = phi i32 [ 0, %left ], [ %v2, %right ]
  ret i32 %v1
}
