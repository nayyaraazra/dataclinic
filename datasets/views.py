import math

import pandas as pd
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import DatasetUploadForm
from .models import Dataset

ROWS_PER_PAGE = 25


@login_required
def dataset_list(request):
    datasets = Dataset.objects.filter(owner=request.user)
    return render(request, 'datasets/list.html', {'datasets': datasets})


@login_required
def dataset_upload(request):
    if request.method == 'POST':
        form = DatasetUploadForm(request.POST, request.FILES)
        if form.is_valid():
            dataset = form.save(commit=False)
            dataset.owner = request.user
            dataset.row_count = form.row_count
            dataset.column_count = form.column_count
            dataset.save()

            messages.success(
                request,
                f'Dataset "{dataset.name}" uploaded ({dataset.row_count} rows, {dataset.column_count} columns).',
            )
            return redirect('datasets:preview', pk=dataset.pk)
    else:
        form = DatasetUploadForm()

    return render(request, 'datasets/upload.html', {'form': form})


@login_required
def dataset_preview(request, pk):
    dataset = get_object_or_404(Dataset, pk=pk, owner=request.user)

    columns = []
    rows = []
    error_message = None
    total_rows = dataset.row_count
    total_pages = max(1, math.ceil(total_rows / ROWS_PER_PAGE))

    try:
        page = int(request.GET.get('page', 1))
    except (TypeError, ValueError):
        page = 1
    page = max(1, min(page, total_pages))

    start_idx = (page - 1) * ROWS_PER_PAGE
    end_idx = start_idx + ROWS_PER_PAGE

    try:
        df = pd.read_csv(dataset.file.path, dtype=str, keep_default_na=False)
        columns = list(df.columns)
        page_df = df.iloc[start_idx:end_idx]
        rows = [
            (start_idx + offset + 1, row_values)
            for offset, row_values in enumerate(page_df.values.tolist())
        ]
    except FileNotFoundError:
        error_message = 'The CSV file for this dataset could not be found on disk.'
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError, OSError):
        error_message = 'Unable to read this CSV file for preview.'

    return render(
        request,
        'datasets/preview.html',
        {
            'dataset': dataset,
            'columns': columns,
            'rows': rows,
            'page': page,
            'total_pages': total_pages,
            'has_previous': page > 1,
            'has_next': page < total_pages,
            'previous_page': page - 1,
            'next_page': page + 1,
            'start_row': start_idx + 1 if rows else 0,
            'end_row': start_idx + len(rows),
            'error_message': error_message,
        },
    )


@login_required
@require_POST
def dataset_delete(request, pk):
    dataset = get_object_or_404(Dataset, pk=pk, owner=request.user)
    name = dataset.name
    dataset.file.delete(save=False)
    dataset.delete()
    messages.success(request, f'Dataset "{name}" deleted.')
    return redirect('datasets:list')
