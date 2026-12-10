import unittest

from verification_policy_queries import query_projection


class PolicyQueryControls(unittest.TestCase):
    def setUp(self):
        self.old = 'import demo.policy as old\n\nmain {\n    "A" -> println\n    old.value("old.literal") -> println\n    "A" -> println\n    old.value(2) -> println\n}\n'
        self.current = self.old.replace('as old', 'as current').replace('    old.value', '    current.value')
        self.stdout = 'A\n7\nA\n8'
        self.migration = {'label': 'Link', 'before': 'old', 'after': 'current'}

    def verify(self):
        return query_projection(self.old, self.current, self.stdout, self.stdout, self.migration)

    def test_aliases_normalize_and_duplicate_labels_remain(self):
        self.assertEqual(self.verify()['originalQueries'], 2)

    def test_import_alias_text_inside_literal_is_not_normalized(self):
        self.current = self.current.replace('"old.literal"', '"current.literal"')
        with self.assertRaisesRegex(ValueError, 'CHANGED_OR_REORDERED'):
            self.verify()

    def test_changed_query_argument_rejected(self):
        self.current = self.current.replace('value(2)', 'value(3)')
        with self.assertRaisesRegex(ValueError, 'CHANGED_OR_REORDERED'):
            self.verify()

    def test_missing_duplicate_occurrence_rejected(self):
        current = self.current[:self.current.rfind('    "A"')]+'}\n'
        with self.assertRaisesRegex(ValueError, 'QUERY_OMITTED'):
            query_projection(self.old, current, self.stdout, 'A\n7', self.migration)

    def test_query_order_cannot_be_changed(self):
        self.current = self.current.replace('current.value(2)', 'current.value("old.literal")', 1)
        with self.assertRaisesRegex(ValueError, 'CHANGED_OR_REORDERED'):
            self.verify()

    def test_only_explicit_value_migration_is_accepted(self):
        self.assertEqual(query_projection(self.old, self.current, self.stdout, 'A\n9\nA\n8',
                         {'label': 'A', 'before': '7', 'after': '9'})['valueChanges'][0]['occurrence'], 1)
        with self.assertRaisesRegex(ValueError, 'VALUE_CHANGED'):
            query_projection(self.old, self.current, self.stdout, 'A\n9\nA\n8', self.migration)

    def test_changed_helper_is_rejected_even_when_call_is_unchanged(self):
        helper = '\nhelper x: Int -> Int { x }\n'
        self.old = self.old.replace('\nmain {', helper+'\nmain {')
        self.current = self.current.replace('\nmain {', helper.replace('{ x }', '{ 0 }')+'\nmain {')
        with self.assertRaisesRegex(ValueError, 'HELPER_CHANGED'):
            self.verify()

    def test_only_generated_bound_rule_locals_may_change_policy_ordinal(self):
        before = '\nmain {\n    "CodegenCacheKeyPolicy.Rule" -> println\n    policy.rule() => rule2Value\n    rule2Value.domain -> println\n}\n'
        after = before.replace('rule2Value', 'rule3Value')
        result = query_projection(before, after, 'CodegenCacheKeyPolicy.Rule\nx',
                                  'CodegenCacheKeyPolicy.Rule\nx', self.migration)
        self.assertEqual(result['originalQueries'], 1)
        with self.assertRaisesRegex(ValueError, 'CHANGED_OR_REORDERED'):
            query_projection(before, after.replace('policy.rule()', 'policy.otherRule()'),
                             'CodegenCacheKeyPolicy.Rule\nx', 'CodegenCacheKeyPolicy.Rule\nx', self.migration)

    def test_unbound_rule_identifier_cannot_be_renamed(self):
        before = '\nmain {\n    "CodegenCacheKeyPolicy.Rule" -> println\n    rule2External -> println\n}\n'
        with self.assertRaisesRegex(ValueError, 'CHANGED_OR_REORDERED'):
            query_projection(before, before.replace('rule2External', 'rule3External'),
                             'CodegenCacheKeyPolicy.Rule\nx', 'CodegenCacheKeyPolicy.Rule\nx', self.migration)


if __name__ == '__main__':
    unittest.main()
