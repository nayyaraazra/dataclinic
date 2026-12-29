import os
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from datasets.models import Dataset

User = get_user_model()


class DatasetUploadTests(TestCase):
    def setUp(self):
        self.tmp_media = tempfile.mkdtemp(prefix='dc_upload_test_')
        self.override = override_settings(MEDIA_ROOT=self.tmp_media)
        self.override.enable()
        self.user = User.objects.create_user(username='alice', password='TestPassword123!')
        self.client.force_login(self.user)

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.tmp_media, ignore_errors=True)

    def test_valid_csv_upload_and_seek_zero(self):
        content = b'code,score\n001,90.50\n002,82.00\n'
        upload = SimpleUploadedFile('valid.csv', content, content_type='text/csv')
        response = self.client.post(reverse('datasets:upload'), {'name': 'Valid CSV', 'file': upload})

        ds = Dataset.objects.get(owner=self.user, name='Valid CSV')
        self.assertRedirects(response, reverse('datasets:preview', args=[ds.pk]))
        self.assertEqual(ds.row_count, 2)
        self.assertEqual(ds.column_count, 2)
        self.assertTrue(os.path.exists(ds.file.path))
        with open(ds.file.path, 'rb') as f:
            self.assertEqual(f.read(), content)
        # Initial profile columns synced automatically
        self.assertEqual(ds.columns.count(), 2)

    def test_reject_wrong_extension(self):
        upload = SimpleUploadedFile('notes.txt', b'a,b\n1,2\n', content_type='text/plain')
        response = self.client.post(reverse('datasets:upload'), {'name': 'Bad Ext', 'file': upload})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Only .csv files are allowed.')
        self.assertEqual(Dataset.objects.count(), 0)

    def test_reject_empty_file(self):
        upload = SimpleUploadedFile('empty.csv', b'', content_type='text/csv')
        response = self.client.post(reverse('datasets:upload'), {'name': 'Empty', 'file': upload})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'empty')
        self.assertEqual(Dataset.objects.count(), 0)

    def test_reject_header_only_csv(self):
        upload = SimpleUploadedFile('header.csv', b'id,name,email\n', content_type='text/csv')
        response = self.client.post(reverse('datasets:upload'), {'name': 'Header Only', 'file': upload})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'at least one column and one data row')
        self.assertEqual(Dataset.objects.count(), 0)

    def test_reject_oversize_file(self):
        with override_settings(MAX_UPLOAD_SIZE_MB=1):
            big_bytes = b'a,b\n' + b'1,2\n' * 300000
            upload = SimpleUploadedFile('big.csv', big_bytes, content_type='text/csv')
            response = self.client.post(reverse('datasets:upload'), {'name': 'Too Big', 'file': upload})
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, '1 MB limit')
            self.assertEqual(Dataset.objects.count(), 0)

    def test_reject_invalid_utf8(self):
        upload = SimpleUploadedFile('bad_utf8.csv', b'name,city\n\xff\xfe,London\n', content_type='text/csv')
        response = self.client.post(reverse('datasets:upload'), {'name': 'Bad Encoding', 'file': upload})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'UTF-8')
        self.assertEqual(Dataset.objects.count(), 0)

    def test_reject_malformed_csv(self):
        upload = SimpleUploadedFile('bad.csv', b'a,b\n1,2\n3,4,5\n', content_type='text/csv')
        response = self.client.post(reverse('datasets:upload'), {'name': 'Bad Parse', 'file': upload})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'valid CSV')
        self.assertEqual(Dataset.objects.count(), 0)

    def test_delete_removes_file_from_disk(self):
        content = b'a,b\n1,2\n'
        upload = SimpleUploadedFile('del.csv', content, content_type='text/csv')
        self.client.post(reverse('datasets:upload'), {'name': 'Delete Me', 'file': upload})
        ds = Dataset.objects.get(name='Delete Me')
        path = ds.file.path
        self.assertTrue(os.path.exists(path))

        response = self.client.post(reverse('datasets:delete', args=[ds.pk]))
        self.assertRedirects(response, reverse('datasets:list'))
        self.assertFalse(Dataset.objects.filter(pk=ds.pk).exists())
        self.assertFalse(os.path.exists(path))
