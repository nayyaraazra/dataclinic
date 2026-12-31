import io
import json
import math
import re

import pandas as pd
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import DatasetUploadForm
from .models import Dataset, IssueStatus, ValidationRule, ValidationRun
from .services.cleaning import apply_cleaning_operations, validate_operations
from .services.profiling import load_dataframe, sync_dataset_profile
from .services.scoring import build_dataset_report

ROWS_PER_PAGE = 25


def _sanitize_filename(name):
    cleaned = re.sub(r'[^A-Za-z0-9_\-]+', '_', name).strip('_')
    return cleaned[:80] or 'dataset'


def _format_rule_params(params):
    if not isinstance(params, dict) or not params:
        return ''
    parts = []
    for key, value in params.items():
        if isinstance(value, list):
            parts.append(f'{key}: {", ".join(str(item) for item in value)}')
        else:
            parts.append(f'{key}: {value}')
    return ', '.join(parts)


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

            # Automatically generate initial column profile on upload
            try:
                sync_dataset_profile(dataset)
            except Exception:
                pass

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


@login_required
def dataset_profile(request, pk):
    dataset = get_object_or_404(Dataset, pk=pk, owner=request.user)
    error_message = None
    profile = None
    try:
        profile = sync_dataset_profile(dataset)
    except FileNotFoundError:
        error_message = 'The CSV file for this dataset could not be found on disk.'
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError, OSError):
        error_message = 'Unable to profile this CSV file.'

    return render(
        request,
        'datasets/profile.html',
        {
            'dataset': dataset,
            'profile': profile,
            'error_message': error_message,
        },
    )


@login_required
def dataset_rules(request, pk):
    dataset = get_object_or_404(Dataset, pk=pk, owner=request.user)
    if not dataset.columns.exists():
        try:
            sync_dataset_profile(dataset)
        except Exception:
            pass
    columns = list(dataset.columns.order_by('id'))
    rules = list(dataset.rules.order_by('id'))
    runs = list(dataset.runs.order_by('-started_at')[:10])
    return render(
        request,
        'datasets/rules.html',
        {
            'dataset': dataset,
            'columns': columns,
            'rules': rules,
            'runs': runs,
            'rule_types': ValidationRule.RuleType.choices,
        },
    )


@login_required
def dataset_validation_history(request, pk):
    dataset = get_object_or_404(Dataset, pk=pk, owner=request.user)
    runs = list(dataset.runs.order_by('-started_at'))
    return render(
        request,
        'datasets/validation.html',
        {
            'dataset': dataset,
            'runs': runs,
        },
    )


@login_required
def validation_run_detail(request, run_id):
    run = get_object_or_404(
        ValidationRun.objects.select_related('dataset'),
        pk=run_id,
        dataset__owner=request.user,
    )
    dataset = run.dataset
    column_names = sorted(
        set(dataset.columns.values_list('name', flat=True))
        | set(run.issues.values_list('column_name', flat=True))
    )
    status_counts = {
        'total': 0,
        'pending': 0,
        'reviewed': 0,
        'resolved': 0,
        'ignored': 0,
    }
    for row in run.issues.values('status').annotate(count=Count('id')):
        cnt = int(row['count'])
        status_counts['total'] += cnt
        if row['status'] in status_counts:
            status_counts[row['status']] = cnt

    raw_snapshot = run.summary.get('rules_snapshot', []) if isinstance(run.summary, dict) else []
    rules_snapshot = [
        {
            **snap,
            'params_display': _format_rule_params(snap.get('parameters')),
        }
        for snap in raw_snapshot
    ]

    return render(
        request,
        'datasets/run_detail.html',
        {
            'dataset': dataset,
            'run': run,
            'statuses': IssueStatus.choices,
            'rule_types': ValidationRule.RuleType.choices,
            'column_names': column_names,
            'status_counts': status_counts,
            'rules_snapshot': rules_snapshot,
        },
    )


@login_required
def dataset_clean(request, pk):
    dataset = get_object_or_404(Dataset, pk=pk, owner=request.user)
    if not dataset.columns.exists():
        try:
            sync_dataset_profile(dataset)
        except Exception:
            pass
    columns = list(dataset.columns.order_by('id').values_list('name', flat=True))
    latest_run = (
        dataset.runs.filter(status=ValidationRun.Status.COMPLETED)
        .order_by('-started_at')
        .first()
    )
    resolved_rows = []
    if latest_run is not None:
        resolved_rows = list(
            latest_run.issues.filter(status=IssueStatus.RESOLVED)
            .values_list('row_number', flat=True)
            .distinct()
            .order_by('row_number')
        )
    return render(
        request,
        'datasets/clean.html',
        {
            'dataset': dataset,
            'columns': columns,
            'latest_run': latest_run,
            'resolved_rows': resolved_rows,
            'resolved_rows_json': json.dumps(resolved_rows),
        },
    )


@login_required
def dataset_report(request, pk):
    dataset = get_object_or_404(Dataset, pk=pk, owner=request.user)
    report = None
    error_message = None
    try:
        report = build_dataset_report(dataset)
    except FileNotFoundError:
        error_message = 'The CSV file for this dataset could not be found on disk.'
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError, OSError):
        error_message = 'Unable to build a report for this CSV file.'

    return render(
        request,
        'reports/report.html',
        {
            'dataset': dataset,
            'report': report,
            'error_message': error_message,
        },
    )


@login_required
def dataset_export(request, pk):
    dataset = get_object_or_404(Dataset, pk=pk, owner=request.user)
    try:
        df = load_dataframe(dataset)
    except FileNotFoundError:
        return HttpResponse('CSV file not found.', status=404)
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError, OSError):
        return HttpResponse('Unable to read CSV file for export.', status=400)

    raw_ops = request.GET.get('ops', '').strip()
    if raw_ops:
        try:
            parsed_ops = json.loads(raw_ops)
        except json.JSONDecodeError:
            return HttpResponse('Invalid cleaning operations JSON.', status=400)
        normalized_ops, error = validate_operations(parsed_ops, list(df.columns))
        if error:
            return HttpResponse(error, status=400)
        cleaned_df, _ = apply_cleaning_operations(df, normalized_ops)
    else:
        cleaned_df = df

    buffer = io.StringIO()
    cleaned_df.to_csv(buffer, index=False, encoding='utf-8')
    csv_bytes = buffer.getvalue().encode('utf-8')

    filename = f'{_sanitize_filename(dataset.name)}_cleaned.csv'
    response = HttpResponse(csv_bytes, content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
