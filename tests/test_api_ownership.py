import json
import shutil
import tempfile
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse

from datasets.models import Dataset, IssueReview, IssueStatus, ValidationRule

User = get_user_model()


class ApiWorkflowAndOwnershipTests(TestCase):
    def setUp(self):
        self.tmp_media = tempfile.mkdtemp(prefix='dc_api_test_')
        self.override = override_settings(MEDIA_ROOT=self.tmp_media)
        self.override.enable()

        self.alice = User.objects.create_user(username='alice', password='TestPassword123!')
        self.bob = User.objects.create_user(username='bob', password='TestPassword123!')

        self.dataset = Dataset.objects.create(
            owner=self.alice,
            name='Alice Data',
            file=ContentFile(
                b'id,email,age\n1,alice@example.com,25\n2,bad-email,15\n2,bad-email,15\n',
                name='alice.csv',
            ),
            row_count=3,
            column_count=3,
        )

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.tmp_media, ignore_errors=True)

    def test_full_api_workflow_and_export(self):
        self.client.force_login(self.alice)

        # Profile
        resp = self.client.get(reverse('api_dataset_profile', args=[self.dataset.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['duplicate_rows'], 1)

        # Create rule
        resp = self.client.post(
            reverse('api_dataset_rules', args=[self.dataset.pk]),
            data=json.dumps({'column_name': 'email', 'rule_type': 'email_format', 'parameters': {}}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 201)
        rule_id = resp.json()['rule']['id']

        # Duplicate identical active rule rejected
        dup_resp = self.client.post(
            reverse('api_dataset_rules', args=[self.dataset.pk]),
            data=json.dumps({'column_name': 'email', 'rule_type': 'email_format', 'parameters': {}}),
            content_type='application/json',
        )
        self.assertEqual(dup_resp.status_code, 400)

        # Toggle rule off then back on
        t1 = self.client.post(reverse('api_rule_toggle', args=[rule_id]))
        self.assertFalse(t1.json()['rule']['is_active'])
        t2 = self.client.post(reverse('api_rule_toggle', args=[rule_id]))
        self.assertTrue(t2.json()['rule']['is_active'])

        # Run validation
        vresp = self.client.post(reverse('api_dataset_validate', args=[self.dataset.pk]))
        self.assertEqual(vresp.status_code, 201)
        run_id = vresp.json()['run']['id']
        self.assertEqual(vresp.json()['run']['summary']['total_issues'], 2)

        # Fetch issues
        iresp = self.client.get(reverse('api_run_issues', args=[run_id]))
        self.assertEqual(iresp.status_code, 200)
        issues = iresp.json()['issues']
        self.assertEqual(len(issues), 2)
        issue_id = issues[0]['id']

        # Review issue atomically creates IssueReview + updates status
        rresp = self.client.post(
            reverse('api_issue_review', args=[issue_id]),
            data=json.dumps({'status': IssueStatus.IGNORED, 'notes': 'Test row'}),
            content_type='application/json',
        )
        self.assertEqual(rresp.status_code, 200)
        self.assertEqual(rresp.json()['issue']['status'], IssueStatus.IGNORED)
        self.assertEqual(IssueReview.objects.filter(issue_id=issue_id, reviewer=self.alice).count(), 1)

        # Clean preview + confirm
        ops = [{'type': 'deduplicate', 'columns': []}]
        c_prev = self.client.post(
            reverse('api_dataset_clean', args=[self.dataset.pk]),
            data=json.dumps({'mode': 'preview', 'operations': ops}),
            content_type='application/json',
        )
        self.assertEqual(c_prev.status_code, 200)
        self.assertEqual(c_prev.json()['rows_after'], 2)

        # Report JSON
        rep = self.client.get(reverse('api_dataset_report', args=[self.dataset.pk]))
        self.assertEqual(rep.status_code, 200)
        self.assertFalse(rep.json()['score']['is_provisional'])

        # Export cleaned CSV
        export_url = reverse('datasets:export', args=[self.dataset.pk]) + f'?ops={quote(json.dumps(ops))}'
        exp = self.client.get(export_url)
        self.assertEqual(exp.status_code, 200)
        self.assertIn('attachment;', exp['Content-Disposition'])
        self.assertIn('Alice_Data_cleaned.csv', exp['Content-Disposition'])
        exported_lines = [line for line in exp.content.decode('utf-8').splitlines() if line]
        self.assertEqual(len(exported_lines), 3)  # header + 2 deduplicated rows

    def test_second_user_gets_404_everywhere(self):
        self.client.force_login(self.alice)
        rule = ValidationRule.objects.create(dataset=self.dataset, column_name='email', rule_type='email_format')
        vresp = self.client.post(reverse('api_dataset_validate', args=[self.dataset.pk]))
        run_id = vresp.json()['run']['id']
        issue_id = self.client.get(reverse('api_run_issues', args=[run_id])).json()['issues'][0]['id']

        # Switch to Bob
        self.client.force_login(self.bob)

        get_urls = [
            reverse('datasets:preview', args=[self.dataset.pk]),
            reverse('datasets:profile', args=[self.dataset.pk]),
            reverse('datasets:rules', args=[self.dataset.pk]),
            reverse('datasets:validation', args=[self.dataset.pk]),
            reverse('datasets:run_detail', args=[run_id]),
            reverse('datasets:clean', args=[self.dataset.pk]),
            reverse('datasets:report', args=[self.dataset.pk]),
            reverse('datasets:export', args=[self.dataset.pk]),
            reverse('api_dataset_preview', args=[self.dataset.pk]),
            reverse('api_dataset_profile', args=[self.dataset.pk]),
            reverse('api_dataset_rules', args=[self.dataset.pk]),
            reverse('api_run_issues', args=[run_id]),
            reverse('api_dataset_report', args=[self.dataset.pk]),
        ]
        for url in get_urls:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 404, f'Expected 404 for GET {url}, got {resp.status_code}')

        post_urls = [
            reverse('datasets:delete', args=[self.dataset.pk]),
            reverse('api_dataset_rules', args=[self.dataset.pk]),
            reverse('api_rule_toggle', args=[rule.pk]),
            reverse('api_rule_delete', args=[rule.pk]),
            reverse('api_dataset_validate', args=[self.dataset.pk]),
            reverse('api_issue_review', args=[issue_id]),
            reverse('api_dataset_clean', args=[self.dataset.pk]),
        ]
        for url in post_urls:
            resp = self.client.post(url, data='{}', content_type='application/json')
            self.assertEqual(resp.status_code, 404, f'Expected 404 for POST {url}, got {resp.status_code}')
