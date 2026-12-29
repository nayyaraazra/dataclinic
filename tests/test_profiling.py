import json

import pandas as pd
from django.test import TestCase

from datasets.models import DatasetColumn
from datasets.services.profiling import detect_column_type, is_missing, profile_dataframe


class ProfilingServiceTests(TestCase):
    def test_is_missing_strips_whitespace(self):
        series = pd.Series(['', '   ', '\t', 'NA', '0', 'hello'])
        result = is_missing(series).tolist()
        self.assertEqual(result, [True, True, True, False, False, False])

    def test_detect_column_types(self):
        self.assertEqual(
            detect_column_type(pd.Series(['10', '20.5', '', '30'])),
            DatasetColumn.DetectedType.NUMERIC,
        )
        self.assertEqual(
            detect_column_type(pd.Series(['2026-01-01', '2026-02-15', ' '])),
            DatasetColumn.DetectedType.DATE,
        )
        self.assertEqual(
            detect_column_type(pd.Series(['yes', 'no', 'YES', ''])),
            DatasetColumn.DetectedType.BOOLEAN,
        )
        self.assertEqual(
            detect_column_type(pd.Series(['alpha', 'beta', 'gamma'])),
            DatasetColumn.DetectedType.TEXT,
        )
        self.assertEqual(
            detect_column_type(pd.Series(['', '   '])),
            DatasetColumn.DetectedType.TEXT,
        )

    def test_profile_dataframe_counts_and_json_serializable(self):
        df = pd.DataFrame(
            {
                'age': ['20', '30', '', '20', '40'],
                'name': ['Alice', 'Bob', '  ', 'Alice', 'Eve'],
                'joined': ['2026-01-01', '2026-01-02', '2026-01-03', '2026-01-01', '2026-01-05'],
                'active': ['yes', 'no', 'yes', 'yes', 'no'],
            },
            index=range(1, 6),
        )
        profile = profile_dataframe(df)

        self.assertEqual(profile['row_count'], 5)
        self.assertEqual(profile['column_count'], 4)
        self.assertEqual(profile['total_missing'], 2)
        self.assertEqual(profile['duplicate_rows'], 1)

        by_name = {c['name']: c for c in profile['columns']}
        self.assertEqual(by_name['age']['detected_type'], 'numeric')
        self.assertEqual(by_name['age']['missing_count'], 1)
        self.assertEqual(by_name['age']['unique_count'], 3)
        self.assertEqual(by_name['name']['missing_count'], 1)
        self.assertEqual(by_name['joined']['detected_type'], 'date')
        self.assertEqual(by_name['active']['detected_type'], 'boolean')

        age_stats = profile['numeric_stats']['age']
        self.assertEqual(age_stats['count'], 4)
        self.assertEqual(age_stats['min'], 20.0)
        self.assertEqual(age_stats['max'], 40.0)
        self.assertEqual(age_stats['mean'], 27.5)

        # Must serialize cleanly to JSON (no numpy types)
        encoded = json.dumps(profile)
        self.assertIsInstance(encoded, str)
