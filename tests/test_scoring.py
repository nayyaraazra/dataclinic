import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings

from datasets.models import Dataset, IssueStatus, ValidationIssue, ValidationRule, ValidationRun
from datasets.services.scoring import compute_quality_score

User = get_user_model()


class QualityScoringTests(TestCase):
    def setUp(self):
        self.tmp_media = tempfile.mkdtemp(prefix='dc_score_test_')
        self.override = override_settings(MEDIA_ROOT=self.tmp_media)
        self.override.enable()
        self.user = User.objects.create_user(username='scorer', password='TestPassword123!')
        self.dataset = Dataset.objects.create(
            owner=self.user,
            name='Score CSV',
            file=ContentFile(b'a,b\n1,x\n2,y\n3,z\n4,w\n', name='score.csv'),
            row_count=4,
            column_count=2,
        )

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.tmp_media, ignore_errors=True)

    def test_provisional_score_without_runs(self):
        profile = {
            'row_count': 4,
            'total_cells': 8,
            'total_missing': 2,  # C = 6/8 = 0.75
            'duplicate_rows': 1,  # U = 1 - 1/4 = 0.75
            'columns': [{'name': 'a'}, {'name': 'b'}],
        }
        result = compute_quality_score(profile, dataset=self.dataset)
        self.assertTrue(result['is_provisional'])
        self.assertIsNone(result['validity'])
        # 100 * (4/7 * 0.75 + 3/7 * 0.75) = 75.0
        self.assertEqual(result['score'], 75.0)

    def test_full_score_excludes_ignored_issues(self):
        rule = ValidationRule.objects.create(dataset=self.dataset, column_name='a', rule_type='required')
        run = ValidationRun.objects.create(
            dataset=self.dataset,
            status=ValidationRun.Status.COMPLETED,
            summary={'total_issues': 2},
        )
        # 1 pending issue + 1 ignored issue on covered column 'a' (4 covered cells)
        ValidationIssue.objects.create(
            run=run, rule=rule, row_number=1, column_name='a', message='m1', status=IssueStatus.PENDING
        )
        ValidationIssue.objects.create(
            run=run, rule=rule, row_number=2, column_name='a', message='m2', status=IssueStatus.IGNORED
        )
        profile = {
            'row_count': 4,
            'total_cells': 8,
            'total_missing': 0,  # C = 1.0
            'duplicate_rows': 0,  # U = 1.0
            'columns': [{'name': 'a'}, {'name': 'b'}],
        }
        # Only 1 non-ignored issue / 4 covered cells => V = 0.75
        # Q = 100 * (0.4*1.0 + 0.3*0.75 + 0.3*1.0) = 92.5
        result = compute_quality_score(profile, dataset=self.dataset, latest_run=run)
        self.assertFalse(result['is_provisional'])
        self.assertEqual(result['validity'], 0.75)
        self.assertEqual(result['score'], 92.5)

    def test_empty_dataset_no_division_by_zero(self):
        profile = {
            'row_count': 0,
            'total_cells': 0,
            'total_missing': 0,
            'duplicate_rows': 0,
            'columns': [],
        }
        result = compute_quality_score(profile)
        self.assertEqual(result['score'], 0.0)
        self.assertTrue(result['is_provisional'])
