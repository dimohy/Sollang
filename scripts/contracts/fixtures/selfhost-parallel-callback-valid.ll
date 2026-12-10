%sollang.struct.request = type { i32, i32 }
%sollang.struct.result = type { ptr, i64, i64 }

define internal void @sollang_parallel_callback_1(ptr %group, i64 %index) {
entry:
  ret void
}

define internal void @sollang_parallel_callback_2(ptr %group, i64 %index) {
entry:
  ret void
}

define internal void @sollang_parallel_callback_3(ptr %group, i64 %index) {
entry:
  ret void
}

define internal void @sollang_parallel_callback_4(ptr %group, i64 %index) {
entry:
  %input = load ptr, ptr %group, align 8
  %input_address = getelementptr %sollang.struct.request, ptr %input, i64 %index
  %item = load %sollang.struct.request, ptr %input_address, align 4
  %mapped = call %sollang.struct.result @sollang_m1_s1(%sollang.struct.request %item)
  %output_address = getelementptr %sollang.struct.result, ptr %input, i64 %index
  store %sollang.struct.result %mapped, ptr %output_address, align 8
  ret void
}
