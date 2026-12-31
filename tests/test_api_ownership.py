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

        # Review issue atomically creates IssueReview + updates status with friendly message
        rresp = self.client.post(
            reverse('api_issue_review', args=[issue_id]),
            data=json.dumps({'status': IssueStatus.IGNORED, 'notes': 'Test row'}),
            content_type='application/json',
        )
        self.assertEqual(rresp.status_code, 200)
        rdata = rresp.json()
        self.assertTrue(rdata['changed'])
        self.assertEqual(rdata['issue']['status'], IssueStatus.IGNORED)
        self.assertEqual(rdata['message'], 'Row 2, email set to Ignored')
        self.assertEqual(rdata['status_counts']['ignored'], 1)
        self.assertEqual(rdata['status_counts']['pending'], 1)
        self.assertEqual(IssueReview.objects.filter(issue_id=issue_id, reviewer=self.alice).count(), 1)

        # Re-submitting same status with no note returns empty message and no extra review row
        noop = self.client.post(
            reverse('api_issue_review', args=[issue_id]),
            data=json.dumps({'status': IssueStatus.IGNORED, 'notes': ''}),
            content_type='application/json',
        )
        self.assertEqual(noop.status_code, 200)
        self.assertFalse(noop.json()['changed'])
        self.assertEqual(noop.json()['message'], '')
        self.assertEqual(IssueReview.objects.filter(issue_id=issue_id, reviewer=self.alice).count(), 1)

        # Rules snapshot exists in summary and survives rule deletion; deleted rule label is '(deleted rule)'
        run_snap = vresp.json()['run']['summary']['rules_snapshot']
        self.assertEqual(len(run_snap), 1)
        self.assertEqual(run_snap[0]['column_name'], 'email')
        self.assertEqual(run_snap[0]['rule_type_label'], 'Email Format')

        # Second run so we can verify bulk review is scoped to run_id only
        vresp2 = self.client.post(reverse('api_dataset_validate', args=[self.dataset.pk]))
        run2_id = vresp2.json()['run']['id']

        # Bulk review on run 1 with status=pending filter should change only the 1 remaining pending issue in run 1
        bresp = self.client.post(
            reverse('api_run_bulk_review', args=[run_id]),
            data=json.dumps({
                'status': IssueStatus.RESOLVED,
                'notes': 'Bulk fix',
                'select_all_matching': True,
                'filters': {'status': IssueStatus.PENDING, 'column': 'email'},
            }),
            content_type='application/json',
        )
        self.assertEqual(bresp.status_code, 200)
        bdata = bresp.json()
        self.assertEqual(bdata['changed_count'], 1)
        self.assertEqual(bdata['message'], '1 issue marked as Resolved')
        self.assertEqual(bdata['status_counts'], {'total': 2, 'pending': 0, 'reviewed': 0, 'resolved': 1, 'ignored': 1})
        # Run 2 must remain untouched (both pending)
        r2_data = self.client.get(reverse('api_run_issues', args=[run2_id])).json()
        self.assertEqual(r2_data['status_counts']['pending'], 2)

        # Value filter check on Run 2
        val_filtered = self.client.get(reverse('api_run_issues', args=[run2_id]) + '?value=bad-email').json()
        self.assertEqual(val_filtered['total_issues'], 2)
        val_none = self.client.get(reverse('api_run_issues', args=[run2_id]) + '?value=no-match').json()
        self.assertEqual(val_none['total_issues'], 0)

        # Explicit issue_ids bulk review on Run 2 ignores foreign issue_id from Run 1
        r2_issue_ids = [i['id'] for i in r2_data['issues']]
        id_resp = self.client.post(
            reverse('api_run_bulk_review', args=[run2_id]),
            data=json.dumps({
                'status': IssueStatus.RESOLVED,
                'notes': 'Selected rows',
                'select_all_matching': False,
                'issue_ids': [r2_issue_ids[0], issue_id],  # issue_id belongs to Run 1
            }),
            content_type='application/json',
        )
        self.assertEqual(id_resp.status_code, 200)
        self.assertEqual(id_resp.json()['changed_count'], 1)
        self.assertEqual(id_resp.json()['status_counts']['resolved'], 1)
        # Run 1 issue_id must remain IGNORED (untouched by Run 2 bulk review)
        r1_after = self.client.get(reverse('api_run_issues', args=[run_id])).json()
        self.assertEqual(r1_after['status_counts']['ignored'], 1)

        # Clean tab links directly to Resolved rows from latest completed run
        clean_page = self.client.get(reverse('datasets:clean', args=[self.dataset.pk]))
        self.assertEqual(clean_page.status_code, 200)
        self.assertContains(clean_page, 'Exclude rows from Resolved issues')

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

        # Deleting the rule keeps issues as '(deleted rule)' while snapshot still shows 'email'
        self.client.post(reverse('api_rule_delete', args=[rule_id]))
        after_del = self.client.get(reverse('api_run_issues', args=[run_id])).json()
        self.assertEqual(after_del['issues'][0]['rule_type_label'], '(deleted rule)')
        self.assertEqual(after_del['run']['summary']['rules_snapshot'][0]['column_name'], 'email')
        detail_page = self.client.get(reverse('datasets:run_detail', args=[run_id]))
        self.assertEqual(detail_page.status_code, 200)
        self.assertContains(detail_page, 'Rules Snapshot (1)')
        self.assertContains(detail_page, 'Email Format')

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
            reverse('api_run_bulk_review', args=[run_id]),
            reverse('api_issue_review', args=[issue_id]),
            reverse('api_dataset_clean', args=[self.dataset.pk]),
        ]
        for url in post_urls:
            resp = self.client.post(url, data='{}', content_type='application/json')
            self.assertEqual(resp.status_code, 404, f'Expected 404 for POST {url}, got {resp.status_code}')
