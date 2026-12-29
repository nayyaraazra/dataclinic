import shutil
import tempfile
from unittest.mock import patch

import pandas as pd
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings

from datasets.models import Dataset, ValidationIssue, ValidationRule, ValidationRun
from datasets.services.validation import (
    execute_validation_run,
    validate_dataframe,
    validate_rule_parameters,
)

User = get_user_model()


class ValidationServiceTests(TestCase):
    def setUp(self):
        self.tmp_media = tempfile.mkdtemp(prefix='dc_val_test_')
        self.override = override_settings(MEDIA_ROOT=self.tmp_media)
        self.override.enable()
        self.user = User.objects.create_user(username='validator', password='TestPassword123!')
        self.dataset = Dataset.objects.create(
            owner=self.user,
            name='Sample',
            file=ContentFile(
                b'id,name,email,age,date,status\n'
                b'1,Alice,alice@example.com,20,2026-01-01,Active\n'
                b'1,,bad-email,15,2026-1-5,active\n'
                b'2,Bob, ,abc,2026-02-30,Inactive\n'
                b'3,Eve,eve@example.com,70,,\n',
                name='sample.csv',
            ),
            row_count=4,
            column_count=6,
        )

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.tmp_media, ignore_errors=True)

    def test_parameter_validation(self):
        _, err = validate_rule_parameters(ValidationRule.RuleType.NUMERIC_RANGE, {})
        self.assertIsNotNone(err)
        _, err = validate_rule_parameters(ValidationRule.RuleType.NUMERIC_RANGE, {'min': 50, 'max': 10})
        self.assertIsNotNone(err)
        cleaned, err = validate_rule_parameters(ValidationRule.RuleType.NUMERIC_RANGE, {'min': 17})
        self.assertIsNone(err)
        self.assertEqual(cleaned, {'min': 17})

        _, err = validate_rule_parameters(ValidationRule.RuleType.DATE_FORMAT, {'format': ''})
        self.assertIsNotNone(err)
        _, err = validate_rule_parameters(ValidationRule.RuleType.ALLOWED_VALUES, {'values': []})
        self.assertIsNotNone(err)

    def test_all_six_rules_and_blank_handling(self):
        rules = [
            ValidationRule.objects.create(dataset=self.dataset, column_name='name', rule_type='required'),
            ValidationRule.objects.create(dataset=self.dataset, column_name='id', rule_type='unique'),
            ValidationRule.objects.create(dataset=self.dataset, column_name='email', rule_type='email_format'),
            ValidationRule.objects.create(
                dataset=self.dataset, column_name='age', rule_type='numeric_range', parameters={'min': 17, 'max': 60}
            ),
            ValidationRule.objects.create(
                dataset=self.dataset, column_name='date', rule_type='date_format', parameters={'format': '%Y-%m-%d'}
            ),
            ValidationRule.objects.create(
                dataset=self.dataset,
                column_name='status',
                rule_type='allowed_values',
                parameters={'values': ['Active', 'Inactive']},
            ),
        ]
        run = execute_validation_run(self.dataset)
        self.assertEqual(run.status, ValidationRun.Status.COMPLETED)

        by_col_rows = {}
        for issue in run.issues.all():
            by_col_rows.setdefault(issue.column_name, []).append((issue.row_number, issue.message))

        # Blank handling: only 'required' flags blanks
        self.assertEqual([r for r, _ in by_col_rows['name']], [2])
        # Unique flags EVERY occurrence (both rows 1 and 2)
        self.assertEqual(sorted(r for r, _ in by_col_rows['id']), [1, 2])
        # Email skips blank row 3
        self.assertEqual([r for r, _ in by_col_rows['email']], [2])
        # Numeric range flags below min (row 2), non-numeric (row 3), above max (row 4)
        self.assertEqual(sorted(r for r, _ in by_col_rows['age']), [2, 3, 4])
        self.assertTrue(any('not a valid number' in msg for r, msg in by_col_rows['age'] if r == 3))
        # Strict date format flags '2026-1-5' (row 2) and invalid calendar date '2026-02-30' (row 3), skips blank row 4
        self.assertEqual(sorted(r for r, _ in by_col_rows['date']), [2, 3])
        # Case-sensitive allowed values flags 'active' (row 2), skips blank row 4
        self.assertEqual([r for r, _ in by_col_rows['status']], [2])

        # History preserved across consecutive runs
        run2 = execute_validation_run(self.dataset)
        self.assertEqual(self.dataset.runs.count(), 2)
        self.assertNotEqual(run.pk, run2.pk)

        # Deleting a rule preserves its historical issues (SET_NULL)
        rules[0].delete()
        self.assertTrue(ValidationIssue.objects.filter(run=run, column_name='name', rule__isnull=True).exists())

    def test_failed_run_is_marked_failed(self):
        with patch('datasets.services.validation.load_dataframe', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                execute_validation_run(self.dataset)

        run = self.dataset.runs.first()
        self.assertEqual(run.status, ValidationRun.Status.FAILED)
        self.assertIn('boom', run.summary.get('error', ''))
        self.assertIsNotNone(run.completed_at)

    def test_issue_cap_safety_valve(self):
        df = pd.DataFrame({'col': [''] * 20}, index=range(1, 21))
        rule = ValidationRule(dataset=self.dataset, column_name='col', rule_type='required')
        issues, summary = validate_dataframe(df, [rule], max_issues_per_rule=5)
        self.assertEqual(len(issues), 5)
        self.assertTrue(summary['capped'])
