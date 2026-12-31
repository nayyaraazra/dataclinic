import math
import re
from datetime import datetime

import pandas as pd
from django.utils import timezone

from datasets.models import IssueStatus, ValidationIssue, ValidationRule, ValidationRun
from datasets.services.profiling import is_missing, load_dataframe

MAX_ISSUES_PER_RULE = 1000
EMAIL_PATTERN = re.compile(r'^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$')


def validate_rule_parameters(rule_type, raw_params):
    """Validate and normalize rule parameters server-side.

    Returns (cleaned_params_dict, error_message_or_none).
    """
    params = raw_params if isinstance(raw_params, dict) else {}

    if rule_type in (
        ValidationRule.RuleType.REQUIRED,
        ValidationRule.RuleType.UNIQUE,
        ValidationRule.RuleType.EMAIL_FORMAT,
    ):
        return {}, None

    if rule_type == ValidationRule.RuleType.NUMERIC_RANGE:
        min_raw = params.get('min', None)
        max_raw = params.get('max', None)
        min_blank = min_raw is None or str(min_raw).strip() == ''
        max_blank = max_raw is None or str(max_raw).strip() == ''

        if min_blank and max_blank:
            return None, 'Provide at least a minimum or maximum value for numeric range.'

        cleaned = {}
        try:
            if not min_blank:
                min_val = float(min_raw)
                if math.isnan(min_val) or math.isinf(min_val):
                    raise ValueError
                cleaned['min'] = int(min_val) if min_val.is_integer() else min_val
            if not max_blank:
                max_val = float(max_raw)
                if math.isnan(max_val) or math.isinf(max_val):
                    raise ValueError
                cleaned['max'] = int(max_val) if max_val.is_integer() else max_val
        except (TypeError, ValueError):
            return None, 'Minimum and maximum values must be valid finite numbers.'

        if 'min' in cleaned and 'max' in cleaned and cleaned['min'] > cleaned['max']:
            return None, 'Minimum value cannot be greater than maximum value.'

        return cleaned, None

    if rule_type == ValidationRule.RuleType.DATE_FORMAT:
        fmt = str(params.get('format', '')).strip()
        if not fmt:
            return None, 'Date format string is required (for example, %Y-%m-%d).'
        # Guard against format strings containing no strftime directives
        if '%' not in fmt:
            return None, 'Date format must include strftime directives such as %Y-%m-%d.'
        return {'format': fmt}, None

    if rule_type == ValidationRule.RuleType.ALLOWED_VALUES:
        raw_values = params.get('values', [])
        if isinstance(raw_values, str):
            raw_values = [item.strip() for item in raw_values.split(',')]
        if not isinstance(raw_values, list):
            return None, 'Allowed values must be a list of strings.'
        cleaned_values = []
        seen = set()
        for item in raw_values:
            text = str(item).strip()
            if text and text not in seen:
                cleaned_values.append(text)
                seen.add(text)
        if not cleaned_values:
            return None, 'Provide at least one allowed value.'
        return {'values': cleaned_values}, None

    return None, 'Unsupported rule type.'


# ---------------------------------------------------------------------------
# Rule checkers: (series, params) -> list[(row_number, original_value, message)]
# Blank-handling policy: only 'required' flags missing values. All others skip.
# Row numbering convention: row 1 is the first data row (header not counted).
# ---------------------------------------------------------------------------

def _check_required(series, _params):
    violations = []
    missing_mask = is_missing(series)
    for row_num, raw_val in series.loc[missing_mask].items():
        violations.append((int(row_num), str(raw_val), 'Value is required and cannot be blank.'))
    return violations


def _check_unique(series, _params):
    violations = []
    missing_mask = is_missing(series)
    non_missing = series.loc[~missing_mask].astype(str).str.strip()
    dup_mask = non_missing.duplicated(keep=False)
    for row_num, val in non_missing.loc[dup_mask].items():
        violations.append((int(row_num), str(series.loc[row_num]), f'Duplicate value "{val}".'))
    return violations


def _check_email_format(series, _params):
    violations = []
    missing_mask = is_missing(series)
    non_missing = series.loc[~missing_mask]
    for row_num, raw_val in non_missing.items():
        val = str(raw_val).strip()
        if not EMAIL_PATTERN.match(val):
            violations.append((int(row_num), str(raw_val), f'Invalid email format: "{val}".'))
    return violations


def _check_numeric_range(series, params):
    violations = []
    min_val = params.get('min')
    max_val = params.get('max')
    missing_mask = is_missing(series)
    non_missing = series.loc[~missing_mask]

    for row_num, raw_val in non_missing.items():
        text = str(raw_val).strip()
        try:
            num = float(text)
            if math.isnan(num) or math.isinf(num):
                raise ValueError
        except ValueError:
            violations.append((int(row_num), str(raw_val), f'Value "{text}" is not a valid number.'))
            continue

        if min_val is not None and num < min_val:
            violations.append(
                (int(row_num), str(raw_val), f'Value {text} is below the minimum ({min_val}).')
            )
        elif max_val is not None and num > max_val:
            violations.append(
                (int(row_num), str(raw_val), f'Value {text} is above the maximum ({max_val}).')
            )
    return violations


def _check_date_format(series, params):
    violations = []
    fmt = params.get('format', '%Y-%m-%d')
    missing_mask = is_missing(series)
    non_missing = series.loc[~missing_mask]

    for row_num, raw_val in non_missing.items():
        text = str(raw_val).strip()
        try:
            parsed = datetime.strptime(text, fmt)
            # Enforce strict formatting (e.g. '2026-1-5' fails '%Y-%m-%d').
            if parsed.strftime(fmt) != text:
                raise ValueError
        except ValueError:
            violations.append(
                (int(row_num), str(raw_val), f'Date "{text}" does not match format "{fmt}".')
            )
    return violations


def _check_allowed_values(series, params):
    violations = []
    # Trimmed, case-sensitive comparison.
    allowed = {str(v).strip() for v in params.get('values', [])}
    missing_mask = is_missing(series)
    non_missing = series.loc[~missing_mask]

    for row_num, raw_val in non_missing.items():
        text = str(raw_val).strip()
        if text not in allowed:
            violations.append(
                (int(row_num), str(raw_val), f'Value "{text}" is not in allowed values.')
            )
    return violations


RULE_DISPATCHER = {
    ValidationRule.RuleType.REQUIRED: _check_required,
    ValidationRule.RuleType.UNIQUE: _check_unique,
    ValidationRule.RuleType.EMAIL_FORMAT: _check_email_format,
    ValidationRule.RuleType.NUMERIC_RANGE: _check_numeric_range,
    ValidationRule.RuleType.DATE_FORMAT: _check_date_format,
    ValidationRule.RuleType.ALLOWED_VALUES: _check_allowed_values,
}


def validate_dataframe(df, rules, max_issues_per_rule=MAX_ISSUES_PER_RULE):
    """Run rule objects against a string-loaded DataFrame.

    Returns (issues_payload_list, summary_dict).
    Each entry in issues_payload_list is a dict ready for ValidationIssue creation.
    """
    issues = []
    by_rule = {}
    by_rule_type = {}
    by_column = {}
    rules_snapshot = []
    any_capped = False

    for rule in rules:
        checker = RULE_DISPATCHER.get(rule.rule_type)
        if checker is None:
            continue

        col_name = rule.column_name
        rule_key = str(rule.pk) if rule.pk is not None else f'{col_name}:{rule.rule_type}'
        rule_label = (
            rule.get_rule_type_display()
            if hasattr(rule, 'get_rule_type_display')
            else str(rule.rule_type)
        )
        rules_snapshot.append({
            'rule_id': rule.pk,
            'column_name': col_name,
            'rule_type': str(rule.rule_type),
            'rule_type_label': rule_label,
            'parameters': dict(rule.parameters or {}),
        })

        if col_name not in df.columns:
            by_rule[rule_key] = {
                'rule_id': rule.pk,
                'column_name': col_name,
                'rule_type': str(rule.rule_type),
                'rule_type_label': rule_label,
                'issue_count': 0,
                'capped': False,
                'error': f'Column "{col_name}" not found in dataset.',
            }
            continue

        raw_violations = checker(df[col_name], rule.parameters or {})
        capped = len(raw_violations) > max_issues_per_rule
        if capped:
            any_capped = True
            raw_violations = raw_violations[:max_issues_per_rule]

        count = len(raw_violations)
        by_rule[rule_key] = {
            'rule_id': rule.pk,
            'column_name': col_name,
            'rule_type': str(rule.rule_type),
            'rule_type_label': rule_label,
            'issue_count': count,
            'capped': capped,
        }
        by_rule_type[str(rule.rule_type)] = by_rule_type.get(str(rule.rule_type), 0) + count
        by_column[col_name] = by_column.get(col_name, 0) + count

        for row_num, original_val, msg in raw_violations:
            issues.append(
                {
                    'rule': rule,
                    'row_number': row_num,
                    'column_name': col_name,
                    'original_value': original_val,
                    'message': msg[:255],
                }
            )

    summary = {
        'total_issues': len(issues),
        'rules_evaluated': len(by_rule),
        'capped': any_capped,
        'rules_snapshot': rules_snapshot,
        'by_rule': by_rule,
        'by_rule_type': by_rule_type,
        'by_column': by_column,
    }
    return issues, summary


def execute_validation_run(dataset):
    """Create and execute a new ValidationRun for the dataset's active rules.

    History is preserved (previous runs are never deleted or overwritten).
    On exception, marks the run 'failed' so it never stays stuck in 'running'.
    """
    run = ValidationRun.objects.create(
        dataset=dataset,
        status=ValidationRun.Status.RUNNING,
    )

    try:
        df = load_dataframe(dataset)
        active_rules = list(dataset.rules.filter(is_active=True).order_by('id'))
        issue_payloads, summary = validate_dataframe(df, active_rules)

        issue_objects = [
            ValidationIssue(
                run=run,
                rule=item['rule'],
                row_number=item['row_number'],
                column_name=item['column_name'],
                original_value=item['original_value'],
                message=item['message'],
                status=IssueStatus.PENDING,
            )
            for item in issue_payloads
        ]
        if issue_objects:
            ValidationIssue.objects.bulk_create(issue_objects, batch_size=500)

        run.status = ValidationRun.Status.COMPLETED
        run.summary = summary
        run.completed_at = timezone.now()
        run.save(update_fields=['status', 'summary', 'completed_at'])
    except Exception as exc:
        run.status = ValidationRun.Status.FAILED
        run.summary = {'error': str(exc)[:500]}
        run.completed_at = timezone.now()
        run.save(update_fields=['status', 'summary', 'completed_at'])
        raise

    return run
