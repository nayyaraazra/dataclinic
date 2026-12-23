import os

import pandas as pd
from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError

from .models import Dataset


class DatasetUploadForm(forms.ModelForm):
    class Meta:
        model = Dataset
        fields = ['name', 'file']
        widgets = {
            'name': forms.TextInput(
                attrs={
                    'class': 'form-control',
                    'placeholder': 'e.g. Student Survey 2026',
                }
            ),
            'file': forms.ClearableFileInput(
                attrs={
                    'class': 'form-control',
                    'accept': '.csv',
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.row_count = 0
        self.column_count = 0

    def clean_file(self):
        uploaded_file = self.cleaned_data.get('file')
        if not uploaded_file:
            raise ValidationError('Please choose a CSV file to upload.')

        # 1. Check extension is .csv
        ext = os.path.splitext(uploaded_file.name)[1].lower()
        if ext != '.csv':
            raise ValidationError('Only .csv files are allowed.')

        # 2. Check file size is under MAX_UPLOAD_SIZE_MB
        max_mb = getattr(settings, 'MAX_UPLOAD_SIZE_MB', 10)
        max_bytes = max_mb * 1024 * 1024
        if uploaded_file.size == 0:
            raise ValidationError('The uploaded CSV file is empty.')
        if uploaded_file.size > max_bytes:
            raise ValidationError(
                f'File size exceeds the {max_mb} MB limit.'
            )

        # 3. Verify the file actually parses with Pandas
        try:
            uploaded_file.seek(0)
            df = pd.read_csv(uploaded_file, dtype=str, keep_default_na=False)
        except pd.errors.EmptyDataError:
            raise ValidationError('The uploaded CSV file is empty or has no columns.')
        except pd.errors.ParserError:
            raise ValidationError(
                'Could not parse this file as a valid CSV. Check delimiters and quotes.'
            )
        except UnicodeDecodeError:
            raise ValidationError(
                'Could not read the file encoding. Please save your CSV as UTF-8.'
            )
        finally:
            uploaded_file.seek(0)

        # 4. Require at least one column and one data row
        if len(df.columns) == 0 or df.empty:
            raise ValidationError('The uploaded CSV file must contain at least one column and one data row.')

        self.row_count = len(df)
        self.column_count = len(df.columns)
        return uploaded_file
