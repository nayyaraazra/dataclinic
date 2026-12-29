import os
import shutil
import tempfile

import pandas as pd
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings

from datasets.models import Dataset
from datasets.services.cleaning import apply_cleaning_operations, validate_operations

User = get_user_model()


class CleaningServiceTests(TestCase):
    def setUp(self):
        self.df = pd.DataFrame(
            {
                'name': ['Alice', 'Bob', 'Alice', 'NA', ''],
                'city': ['NYC', 'LA', 'NYC', 'LA', 'Boston'],
            },
            index=range(1, 6),
        )

    def test_fixed_order_and_original_row_numbers(self):
        ops, err = validate_operations(
            [
                {'type': 'deduplicate', 'columns': []},
                {'type': 'exclude', 'rows': [4]},
                {'type': 'fill', 'column': 'name', 'value': 'Unknown'},
                {'type': 'replace', 'column': 'name', 'old_value': 'NA', 'new_value': 'Missing'},
            ],
            ['name', 'city'],
        )
        self.assertIsNone(err)

        cleaned, report = apply_cleaning_operations(self.df, ops)
        # Original DataFrame unchanged
        self.assertEqual(len(self.df), 5)
        self.assertEqual(self.df.at[4, 'name'], 'NA')

        # Order: replace -> fill -> exclude (row 4) -> deduplicate (removes row 3)
        self.assertEqual(report['operation_order'], ['replace', 'fill', 'exclude', 'deduplicate'])
        self.assertEqual(report['rows_before'], 5)
        self.assertEqual(report['rows_after'], 3)
        self.assertEqual(report['rows_excluded'], 1)
        self.assertEqual(report['duplicates_removed'], 1)
        self.assertEqual(report['cells_changed'], 2)  # 1 replace on row 4 + 1 fill on row 5
        self.assertEqual(list(cleaned['name']), ['Alice', 'Bob', 'Unknown'])

    def test_invalid_operations_rejected(self):
        _, err = validate_operations([{'type': 'fill', 'column': 'missing_col', 'value': 'x'}], ['name'])
        self.assertIsNotNone(err)
        _, err = validate_operations([{'type': 'exclude', 'rows': [0]}], ['name'])
        self.assertIsNotNone(err)
        _, err = validate_operations([{'type': 'drop_table'}], ['name'])
        self.assertIsNotNone(err)

    def test_original_file_on_disk_unchanged(self):
        tmp_media = tempfile.mkdtemp(prefix='dc_clean_test_')
        try:
            with override_settings(MEDIA_ROOT=tmp_media):
                user = User.objects.create_user(username='cleaner', password='TestPassword123!')
                original_bytes = b'name,city\nAlice,NYC\nAlice,NYC\n'
                ds = Dataset.objects.create(
                    owner=user,
                    name='Immutable',
                    file=ContentFile(original_bytes, name='immutable.csv'),
                    row_count=2,
                    column_count=2,
                )
                df = pd.read_csv(ds.file.path, dtype=str, keep_default_na=False)
                cleaned, report = apply_cleaning_operations(df, [{'type': 'deduplicate', 'columns': []}])
                self.assertEqual(len(cleaned), 1)
                self.assertEqual(report['duplicates_removed'], 1)
                with open(ds.file.path, 'rb') as f:
                    self.assertEqual(f.read(), original_bytes)
        finally:
            shutil.rmtree(tmp_media, ignore_errors=True)
