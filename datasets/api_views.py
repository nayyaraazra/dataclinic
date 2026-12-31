import json
import math
from urllib.parse import quote

import pandas as pd
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from .models import (
    Dataset,
    IssueReview,
    IssueStatus,
    ValidationIssue,
    ValidationRule,
    ValidationRun,
)
from .services.cleaning import apply_cleaning_operations, validate_operations
from .services.profiling import load_dataframe, sync_dataset_profile
from .services.scoring import build_dataset_report
from .services.validation import execute_validation_run, validate_rule_parameters

ISSUES_PER_PAGE = 25
PREVIEW_ROWS_PER_PAGE = 25


# ---------------------------------------------------------------------------
# Ownership helpers (always filter through owner chain)
# ---------------------------------------------------------------------------

def _get_owned_dataset(user, pk):
    return get_object_or_404(Dataset, pk=pk, owner=user)


def _get_owned_rule(user, rule_id):
    return get_object_or_404(
        ValidationRule.objects.select_related('dataset'),
        pk=rule_id,
        dataset__owner=user,
    )


def _get_owned_run(user, run_id):
    return get_object_or_404(
        ValidationRun.objects.select_related('dataset'),
        pk=run_id,
        dataset__owner=user,
    )


def _get_owned_issue(user, issue_id):
    return get_object_or_404(
        ValidationIssue.objects.select_related('run', 'run__dataset', 'rule'),
        pk=issue_id,
        run__dataset__owner=user,
    )


def _parse_json_body(request):
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, JsonResponse({'error': 'Invalid JSON payload.'}, status=400)
    if not isinstance(data, dict):
        return None, JsonResponse({'error': 'JSON body must be an object.'}, status=400)
    return data, None


def _serialize_rule(rule):
    return {
        'id': rule.pk,
        'dataset_id': rule.dataset_id,
        'column_name': rule.column_name,
        'rule_type': rule.rule_type,
        'rule_type_label': rule.get_rule_type_display(),
        'parameters': rule.parameters,
        'is_active': rule.is_active,
    }


def _serialize_run(run):
    return {
        'id': run.pk,
        'dataset_id': run.dataset_id,
        'started_at': run.started_at.isoformat(),
        'completed_at': run.completed_at.isoformat() if run.completed_at else None,
        'status': run.status,
        'summary': run.summary,
        'detail_url': reverse('datasets:run_detail', args=[run.pk]),
    }


def _filter_run_issues(run, status_filter='', column_filter='', rule_type_filter='', value_filter=''):
    qs = run.issues.select_related('rule').order_by('row_number', 'column_name', 'id')
    if status_filter and status_filter in IssueStatus.values:
        qs = qs.filter(status=status_filter)
    if column_filter:
        qs = qs.filter(column_name=column_filter)
    if rule_type_filter:
        if rule_type_filter == 'deleted':
            qs = qs.filter(rule__isnull=True)
        elif rule_type_filter in ValidationRule.RuleType.values:
            qs = qs.filter(rule__rule_type=rule_type_filter)
    if value_filter != '':
        qs = qs.filter(original_value__icontains=value_filter)
    return qs


def _get_run_status_counts(run):
    counts = {
        'total': 0,
        'pending': 0,
        'reviewed': 0,
        'resolved': 0,
        'ignored': 0,
    }
    for row in run.issues.values('status').annotate(count=Count('id')):
        status = row['status']
        cnt = int(row['count'])
        counts['total'] += cnt
        if status in counts:
            counts[status] = cnt
    return counts


# ---------------------------------------------------------------------------
# Dataset list, preview, profile
# ---------------------------------------------------------------------------

@login_required
@require_GET
def api_dataset_list(request):
    datasets = Dataset.objects.filter(owner=request.user)
    return JsonResponse({
        'datasets': [
            {
                'id': ds.pk,
                'name': ds.name,
                'row_count': ds.row_count,
                'column_count': ds.column_count,
                'uploaded_at': ds.uploaded_at.isoformat(),
                'preview_url': reverse('datasets:preview', args=[ds.pk]),
            }
            for ds in datasets
        ]
    })


@login_required
@require_GET
def api_dataset_preview(request, pk):
    dataset = _get_owned_dataset(request.user, pk)
    try:
        df = load_dataframe(dataset)
    except FileNotFoundError:
        return JsonResponse({'error': 'CSV file not found on disk.'}, status=404)
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError, OSError):
        return JsonResponse({'error': 'Unable to read CSV file.'}, status=400)

    total_rows = int(len(df))
    total_pages = max(1, math.ceil(total_rows / PREVIEW_ROWS_PER_PAGE))
    try:
        page = int(request.GET.get('page', 1))
    except (TypeError, ValueError):
        page = 1
    page = max(1, min(page, total_pages))

    start_idx = (page - 1) * PREVIEW_ROWS_PER_PAGE
    end_idx = start_idx + PREVIEW_ROWS_PER_PAGE
    page_df = df.iloc[start_idx:end_idx]

    return JsonResponse({
        'dataset_id': dataset.pk,
        'name': dataset.name,
        'columns': list(df.columns),
        'rows': [
            {'row_number': start_idx + offset + 1, 'values': values}
            for offset, values in enumerate(page_df.values.tolist())
        ],
        'page': page,
        'total_pages': total_pages,
        'total_rows': total_rows,
    })


@login_required
@require_GET
def api_dataset_profile(request, pk):
    dataset = _get_owned_dataset(request.user, pk)
    try:
        profile = sync_dataset_profile(dataset)
    except FileNotFoundError:
        return JsonResponse({'error': 'CSV file not found on disk.'}, status=404)
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError, OSError):
        return JsonResponse({'error': 'Unable to profile CSV file.'}, status=400)

    return JsonResponse({
        'dataset_id': dataset.pk,
        'name': dataset.name,
        **profile,
    })


# ---------------------------------------------------------------------------
# Validation rules (list, create, toggle, delete)
# ---------------------------------------------------------------------------

@login_required
def api_dataset_rules(request, pk):
    dataset = _get_owned_dataset(request.user, pk)

    if request.method == 'GET':
        rules = dataset.rules.order_by('id')
        return JsonResponse({'rules': [_serialize_rule(r) for r in rules]})

    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed.'}, status=405)

    data, error_resp = _parse_json_body(request)
    if error_resp:
        return error_resp

    column_name = str(data.get('column_name', '')).strip()
    rule_type = str(data.get('rule_type', '')).strip()
    raw_params = data.get('parameters', {})

    # Validate column exists in this dataset
    valid_columns = set(dataset.columns.values_list('name', flat=True))
    if not valid_columns:
        try:
            profile = sync_dataset_profile(dataset)
            valid_columns = {c['name'] for c in profile['columns']}
        except Exception:
            return JsonResponse({'error': 'Unable to inspect dataset columns.'}, status=400)

    if column_name not in valid_columns:
        return JsonResponse({'error': f'Column "{column_name}" does not exist in this dataset.'}, status=400)

    # Validate rule type
    valid_rule_types = set(ValidationRule.RuleType.values)
    if rule_type not in valid_rule_types:
        return JsonResponse({'error': f'Invalid rule type: "{rule_type}".'}, status=400)

    # Validate parameters server-side
    cleaned_params, param_error = validate_rule_parameters(rule_type, raw_params)
    if param_error:
        return JsonResponse({'error': param_error}, status=400)

    # Reject duplicate identical active rule
    duplicate_exists = dataset.rules.filter(
        column_name=column_name,
        rule_type=rule_type,
        parameters=cleaned_params,
        is_active=True,
    ).exists()
    if duplicate_exists:
        return JsonResponse(
            {'error': 'An identical active rule already exists for this column.'},
            status=400,
        )

    rule = ValidationRule.objects.create(
        dataset=dataset,
        column_name=column_name,
        rule_type=rule_type,
        parameters=cleaned_params,
        is_active=True,
    )
    return JsonResponse({'rule': _serialize_rule(rule)}, status=201)


@login_required
@require_POST
def api_rule_toggle(request, rule_id):
    rule = _get_owned_rule(request.user, rule_id)
    rule.is_active = not rule.is_active
    rule.save(update_fields=['is_active'])
    return JsonResponse({'rule': _serialize_rule(rule)})


@login_required
@require_POST
def api_rule_delete(request, rule_id):
    rule = _get_owned_rule(request.user, rule_id)
    deleted_id = rule.pk
    rule.delete()
    return JsonResponse({'deleted_id': deleted_id})


# ---------------------------------------------------------------------------
# Validation execution & issue listing/review
# ---------------------------------------------------------------------------

@login_required
@require_POST
def api_dataset_validate(request, pk):
    dataset = _get_owned_dataset(request.user, pk)
    try:
        run = execute_validation_run(dataset)
    except Exception as exc:
        return JsonResponse({'error': f'Validation failed: {exc}'}, status=500)

    return JsonResponse({'run': _serialize_run(run)}, status=201)


@login_required
@require_GET
def api_run_issues(request, run_id):
    run = _get_owned_run(request.user, run_id)
    qs = _filter_run_issues(
        run,
        status_filter=request.GET.get('status', '').strip(),
        column_filter=request.GET.get('column', '').strip(),
        rule_type_filter=request.GET.get('rule_type', '').strip(),
        value_filter=request.GET.get('value', '').strip(),
    )

    paginator = Paginator(qs, ISSUES_PER_PAGE)
    page_obj = paginator.get_page(request.GET.get('page', 1))

    issues = [
        {
            'id': issue.pk,
            'row_number': issue.row_number,
            'column_name': issue.column_name,
            'original_value': issue.original_value,
            'message': issue.message,
            'status': issue.status,
            'rule_id': issue.rule_id,
            'rule_type': issue.rule.rule_type if issue.rule else None,
            'rule_type_label': issue.rule.get_rule_type_display() if issue.rule else '(deleted rule)',
            'review_count': issue.reviews.count(),
        }
        for issue in page_obj.object_list
    ]

    return JsonResponse({
        'run': _serialize_run(run),
        'status_counts': _get_run_status_counts(run),
        'issues': issues,
        'page': page_obj.number,
        'total_pages': page_obj.paginator.num_pages,
        'total_issues': page_obj.paginator.count,
        'has_previous': page_obj.has_previous(),
        'has_next': page_obj.has_next(),
    })


@login_required
@require_POST
def api_run_bulk_review(request, run_id):
    run = _get_owned_run(request.user, run_id)
    data, error_resp = _parse_json_body(request)
    if error_resp:
        return error_resp

    action = str(data.get('status') or data.get('action') or '').strip()
    notes = str(data.get('notes', '')).strip()
    filters = data.get('filters') if isinstance(data.get('filters'), dict) else {}
    has_issue_ids = 'issue_ids' in data and data.get('issue_ids') is not None
    select_all_matching = bool(data.get('select_all_matching', not has_issue_ids))

    if action not in IssueStatus.values:
        return JsonResponse({'error': f'Invalid review status: "{action}".'}, status=400)

    if select_all_matching or not has_issue_ids:
        qs = _filter_run_issues(
            run,
            status_filter=str(filters.get('status', '')).strip(),
            column_filter=str(filters.get('column', '')).strip(),
            rule_type_filter=str(filters.get('rule_type', '')).strip(),
            value_filter=str(filters.get('value', '')).strip(),
        )
    else:
        raw_ids = data.get('issue_ids')
        if not isinstance(raw_ids, list) or len(raw_ids) == 0:
            return JsonResponse({'error': 'Provide a non-empty list of issue IDs.'}, status=400)
        parsed_ids = []
        for item in raw_ids:
            try:
                parsed_ids.append(int(item))
            except (TypeError, ValueError):
                return JsonResponse({'error': f'Invalid issue ID: "{item}".'}, status=400)
        # Strictly scope to issues belonging to this run
        qs = run.issues.filter(pk__in=parsed_ids)

    with transaction.atomic():
        total_matched = qs.count()
        to_update_qs = qs.exclude(status=action)
        target_ids = list(to_update_qs.values_list('id', flat=True))
        changed_count = len(target_ids)

        if target_ids:
            ValidationIssue.objects.filter(pk__in=target_ids, run=run).update(status=action)
            reviews = [
                IssueReview(
                    issue_id=issue_id,
                    reviewer=request.user,
                    action=action,
                    notes=notes,
                )
                for issue_id in target_ids
            ]
            IssueReview.objects.bulk_create(reviews, batch_size=500)

    status_label = IssueStatus(action).label
    if changed_count > 0:
        noun = 'issue' if changed_count == 1 else 'issues'
        message = f'{changed_count} {noun} marked as {status_label}'
    else:
        message = ''

    return JsonResponse({
        'changed_count': changed_count,
        'total_matched': total_matched,
        'status': action,
        'status_label': status_label,
        'message': message,
        'status_counts': _get_run_status_counts(run),
    })


@login_required
@require_POST
def api_issue_review(request, issue_id):
    issue = _get_owned_issue(request.user, issue_id)
    data, error_resp = _parse_json_body(request)
    if error_resp:
        return error_resp

    action = str(data.get('status') or data.get('action') or '').strip()
    notes = str(data.get('notes', '')).strip()

    if action not in IssueStatus.values:
        return JsonResponse({'error': f'Invalid review status: "{action}".'}, status=400)

    previous_status = issue.status
    changed = previous_status != action
    review_payload = None

    if changed or notes:
        with transaction.atomic():
            review = IssueReview.objects.create(
                issue=issue,
                reviewer=request.user,
                action=action,
                notes=notes,
            )
            if changed:
                issue.status = action
                issue.save(update_fields=['status'])
        review_payload = {
            'id': review.pk,
            'action': review.action,
            'notes': review.notes,
            'reviewer': request.user.username,
            'reviewed_at': review.reviewed_at.isoformat(),
        }

    status_label = IssueStatus(action).label
    if changed:
        message = f'Row {issue.row_number}, {issue.column_name} set to {status_label}'
    elif notes:
        message = f'Note saved for Row {issue.row_number}, {issue.column_name}'
    else:
        message = ''

    return JsonResponse({
        'changed': changed,
        'message': message,
        'status_counts': _get_run_status_counts(issue.run),
        'issue': {
            'id': issue.pk,
            'row_number': issue.row_number,
            'column_name': issue.column_name,
            'status': issue.status,
            'status_label': issue.get_status_display(),
            'review_count': issue.reviews.count(),
        },
        'review': review_payload,
    })


# ---------------------------------------------------------------------------
# Selective cleaning & quality report
# ---------------------------------------------------------------------------

@login_required
@require_POST
def api_dataset_clean(request, pk):
    dataset = _get_owned_dataset(request.user, pk)
    data, error_resp = _parse_json_body(request)
    if error_resp:
        return error_resp

    mode = str(data.get('mode', 'preview')).strip().lower()
    if mode not in ('preview', 'confirm'):
        return JsonResponse({'error': 'Mode must be "preview" or "confirm".'}, status=400)

    raw_ops = data.get('operations', [])
    try:
        df = load_dataframe(dataset)
    except FileNotFoundError:
        return JsonResponse({'error': 'CSV file not found on disk.'}, status=404)
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError, OSError):
        return JsonResponse({'error': 'Unable to read CSV file for cleaning.'}, status=400)

    normalized_ops, op_error = validate_operations(raw_ops, list(df.columns))
    if op_error:
        return JsonResponse({'error': op_error}, status=400)

    _, report = apply_cleaning_operations(df, normalized_ops)
    response_payload = {
        'mode': mode,
        'operations': normalized_ops,
        **report,
    }
    if mode == 'confirm':
        ops_json = json.dumps(normalized_ops)
        export_url = reverse('datasets:export', args=[dataset.pk]) + f'?ops={quote(ops_json)}'
        response_payload['confirmed'] = True
        response_payload['export_url'] = export_url

    return JsonResponse(response_payload)


@login_required
@require_GET
def api_dataset_report(request, pk):
    dataset = _get_owned_dataset(request.user, pk)
    try:
        report = build_dataset_report(dataset)
    except FileNotFoundError:
        return JsonResponse({'error': 'CSV file not found on disk.'}, status=404)
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError, OSError):
        return JsonResponse({'error': 'Unable to generate quality report.'}, status=400)

    return JsonResponse(report)
