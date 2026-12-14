"""Run directly with --llvm-bin from the Sollang root."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import compare_ir


TRIPLE = b'target triple = "x86_64-pc-windows-msvc"\n'
LOAD = b"""define i32 @sample(ptr %p) {
entry:
  %x = load i32, ptr %p
  ret i32 %x
}
"""
RETURN = b"define i32 @sample(ptr %p) { ret i32 0 }\n"


class IrComparisonTests(unittest.TestCase):
    def compare(self, left, right):
        with TemporaryDirectory(dir="artifacts", prefix="ir-check-") as folder:
            before = Path(folder) / "before.ll"
            after = Path(folder) / "after.ll"
            before.write_bytes(left)
            after.write_bytes(right)
            return compare_ir.compare(before, after, self.llvm_bin)

    def test_ignore_source_text_and_comments(self):
        text = b'@s = constant [10 x i8] c" = load i8"\n; %x = load i32, ptr %p\n'
        result = self.compare(TRIPLE + LOAD, TRIPLE + text + RETURN)
        self.assertEqual(result["afterMinusBefore"]["INST_LOAD"], -1)
        self.assertEqual(result["afterMinusBefore"]["INST_RET"], 0)
        self.assertNotIn("INST_LOAD", result["after"]["counts"])

    def test_identical_multifunction_modules(self):
        body = TRIPLE + LOAD + RETURN.replace(b"sample", b"other")
        result = self.compare(body, body)
        self.assertEqual(result["before"]["counts"]["functions"], 2)
        self.assertFalse(any(result["afterMinusBefore"].values()))

    def test_freeze_after_extract(self):
        aggregate = b"""define i32 @sum({ i32, i32 } %pair) {
  %both = freeze { i32, i32 } %pair
  %x = extractvalue { i32, i32 } %both, 0
  %y = extractvalue { i32, i32 } %both, 1
  %z = add i32 %x, %y
  ret i32 %z
}
"""
        scalar = b"""define i32 @sum({ i32, i32 } %pair) {
  %a = extractvalue { i32, i32 } %pair, 0
  %b = extractvalue { i32, i32 } %pair, 1
  %x = freeze i32 %a
  %y = freeze i32 %b
  %z = add i32 %x, %y
  ret i32 %z
}
"""
        result = self.compare(TRIPLE + aggregate, TRIPLE + scalar)
        self.assertEqual(result["before"]["counts"].get("INST_FREEZE"), 1)
        self.assertEqual(result["after"]["counts"].get("INST_FREEZE"), 2)
        self.assertEqual(result["afterMinusBefore"]["INST_FREEZE"], 1)
        self.assertEqual(result["afterMinusBefore"]["INST_EXTRACTVAL"], 0)

    def test_unknown_function_record_is_not_silently_ignored(self):
        report = """  Block ID #12 (FUNCTION_BLOCK):
  Num Instances: 1
  Num Records: 3
  Record Histogram:
    1  2  2.0  DECLAREBLOCKS
    1  7  7.0  UnknownCode999
    1  9  9.0  INST_RET
"""
        with self.assertRaisesRegex(ValueError, "UnknownCode999"):
            compare_ir.instruction_counts(report)

    def test_freeze_code_only_in_function_block(self):
        report = """  Block ID #11 (CONSTANTS_BLOCK):
  Record Histogram:
    7  8  2.0  UnknownCode58
  Block ID #12 (FUNCTION_BLOCK):
  Num Instances: 1
  Num Records: 3
  Record Histogram:
    1  2  2.0  DECLAREBLOCKS
    1  9  9.0  INST_RET
    1  6  6.0  UnknownCode58
"""
        records = compare_ir.instruction_counts(report)
        self.assertEqual(records["INST_FREEZE"], 1)
        named = report.replace("UnknownCode58", "INST_FREEZE")
        self.assertEqual(records, compare_ir.instruction_counts(named))

    def test_invalid_ir(self):
        with self.assertRaisesRegex(ValueError, "llvm-as"):
            self.compare(TRIPLE + RETURN, TRIPLE + b"define void @broken() { ret i32 0 }\n")

    def test_no_function_body(self):
        with self.assertRaisesRegex(ValueError, "FUNCTION_BLOCK"):
            self.compare(TRIPLE + b"declare void @only()\n", TRIPLE + LOAD)

    def test_different_target_or_layout(self):
        for header in (b'target triple = "wasm32-unknown-unknown"\n',
                       TRIPLE + b'target datalayout = "e-p:64:64"\n'):
            with self.subTest(header=header), self.assertRaisesRegex(ValueError, "target mismatch"):
                self.compare(TRIPLE + LOAD, header + LOAD)

    def test_missing_target(self):
        with self.assertRaisesRegex(ValueError, "target triple"):
            self.compare(LOAD, LOAD)

    def test_incomplete_histogram(self):
        report = """  Block ID #12 (FUNCTION_BLOCK):
  Num Instances: 1
  Num Records: 3
  Record Histogram:
    1  2  2.0  DECLAREBLOCKS
    1  9  9.0  INST_RET
"""
        with self.assertRaisesRegex(ValueError, "incomplete"):
            compare_ir.instruction_counts(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llvm-bin", type=Path, required=True)
    IrComparisonTests.llvm_bin = parser.parse_args().llvm_bin.resolve()
    unittest.main(argv=[__file__], verbosity=2)
