"""The writer and reader must agree on which inputs a focused compiler pair covers."""

import unittest

from interpolation_current_source import ROOT, sha, source_identity


class InterpolationSourceIdentityTests(unittest.TestCase):
    def test_each_document_has_its_own_digest_without_a_compiler_receipt(self):
        for name in ("docs/AI_SLG_BEST_PRACTICES.md", "docs/SPEC.md"):
            with self.subTest(name=name):
                self.assertEqual(source_identity(name, {}, {}),
                                 {"path": name, "kind": "document", "sha256": sha(ROOT / name)})

    def test_document_pin_is_enforced_when_present(self):
        name = "docs/SPEC.md"
        key = str(ROOT / name)
        for left, right in (({}, {key: "bad"}), ({key: "bad"}, {})):
            with self.assertRaisesRegex(ValueError, "CURRENT_SOURCE_NOT_BOUND_TO_PAIR"):
                source_identity(name, left, right)

    def test_csharp_and_slg_inputs_require_both_receipts(self):
        for name in ("src/Sollang.Compiler/Semantics/SemanticCompiler.cs", "selfhost/ir/interpolation.slg"):
            key = str(ROOT / name)
            good = {key: sha(ROOT / name)}
            self.assertEqual(source_identity(name, good, good)["kind"], "paired-source")
            for bad in ({}, {key: "bad"}):
                for left, right in ((good, bad), (bad, good)):
                    with self.subTest(name=name, left=left, right=right):
                        with self.assertRaisesRegex(ValueError, "CURRENT_SOURCE_NOT_BOUND_TO_PAIR"):
                            source_identity(name, left, right)

    def test_unsupported_input_cannot_use_document_policy(self):
        for name in ("docs/STDLIB_EVOLUTION.md", "docs/../docs/SPEC.md", "scripts/interpolation_current_source.py"):
            pins = {str((ROOT / name).resolve()): sha(ROOT / name)}
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "CURRENT_SOURCE_(KIND|PATH)_INVALID"):
                    source_identity(name, pins, pins)
