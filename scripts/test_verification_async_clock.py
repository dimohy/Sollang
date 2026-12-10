import unittest
from verification_async_clock import instrument_snapshot_clock

CHECKPOINT='probe.printSnapshot'
SYMBOL='sollang_fn_$'+CHECKPOINT.encode().hex().upper()
SOURCE=('define internal i64 @sollang_now_millis() #0 {\nentry:\n'
        '  %millis = call i64 @GetTickCount64()\n  ret i64 %millis\n}\n'
        f'define internal void @{SYMBOL}() {{\nentry:\n  ret void\n}}\n')

class ClockTests(unittest.TestCase):
    def call(self,text=SOURCE,**values):
        return instrument_snapshot_clock(text,CHECKPOINT,values.get('release',4),values.get('base',1000),values.get('delay',5))
    def test_controlled_transition_and_checkpoint(self):
        text=self.call()
        self.assertIn('icmp uge i64 %matrix_clock_phase, 4',text)
        self.assertIn('i64 1005, i64 1000',text)
        self.assertIn('store i64 %matrix_clock_next',text)
        self.assertNotIn('call i64 @GetTickCount64()',text)
    def test_native_clock_local_identity(self):
        self.assertIn('matrix_clock_now',self.call(SOURCE.replace('%millis','%value').replace(' #0','')))
    def test_missing_clock(self):
        with self.assertRaisesRegex(ValueError,'FUNCTION_NOT_UNIQUE'):self.call(SOURCE.replace('@sollang_now_millis','@other'))
    def test_changed_clock_semantics(self):
        with self.assertRaisesRegex(ValueError,'CLOCK_BODY_CHANGED'):self.call(SOURCE.replace('ret i64 %millis','ret i64 0'))
    def test_missing_checkpoint(self):
        with self.assertRaisesRegex(ValueError,'FUNCTION_NOT_UNIQUE'):self.call(SOURCE.replace(SYMBOL,'other'))
    def test_duplicate_checkpoint(self):
        with self.assertRaisesRegex(ValueError,'FUNCTION_NOT_UNIQUE'):self.call(SOURCE+SOURCE[SOURCE.index('define internal void'):])
    def test_reinstrumentation_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'ALREADY_INSTRUMENTED'):self.call(self.call())
    def test_invalid_contract_before_link(self):
        for values in [dict(release=0),dict(delay=0),dict(base=True),dict(base=2**63)]:
            with self.subTest(values=values),self.assertRaisesRegex(ValueError,'CONTRACT'):self.call(**values)

if __name__=='__main__':unittest.main()
