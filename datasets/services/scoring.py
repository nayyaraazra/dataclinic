from datasets.models import IssueStatus, ValidationRun
from datasets.services.profiling import load_dataframe, profile_dataframe


def _clamp(value, low=0.0, high=1.0):
    return max(low, min(high, value))


def compute_quality_score(profile, dataset=None, latest_run=None):
    """Compute DataClinic's internal quality score:

        Q = 100 * (0.4*C + 0.3*V + 0.3*U)

    Definitions:
      - C (Completeness): non-missing cells / total cells.
      - U (Uniqueness):   1 - (duplicate rows / total rows).
      - V (Validity):     1 - (distinct non-ignored (row_number, column_name)
                          cells flagged in the latest completed run /
                          (total_rows * number of dataset columns covered by
                          at least one active rule)).

    Ignored issues are excluded from V so dismissed false positives do not
    penalize the score. If no completed run exists or no active rules cover any
    dataset column, V is reported as None ("not assessed") and the score is
    marked provisional using rescaled weights (4/7 for C, 3/7 for U).
    """
    total_rows = int(profile.get('row_count', 0))
    total_cells = int(profile.get('total_cells', 0))
    total_missing = int(profile.get('total_missing', 0))
    duplicate_rows = int(profile.get('duplicate_rows', 0))
    column_names = {col['name'] for col in profile.get('columns', [])}

    # Completeness
    if total_cells > 0:
        completeness = _clamp((total_cells - total_missing) / total_cells)
    else:
        completeness = 0.0

    # Uniqueness
    if total_rows > 0:
        uniqueness = _clamp(1.0 - (duplicate_rows / total_rows))
    else:
        uniqueness = 0.0

    # Validity
    validity = None
    flagged_cells = 0
    covered_columns = []
    covered_cells = 0
    issues_by_column = {}
    issues_by_rule_type = {}
    issues_by_status = {}
    run_info = None

    if dataset is not None and latest_run is None:
        latest_run = (
            dataset.runs.filter(status=ValidationRun.Status.COMPLETED)
            .order_by('-started_at')
            .first()
        )

    if dataset is not None:
        active_cols = (
            dataset.rules.filter(is_active=True)
            .values_list('column_name', flat=True)
            .distinct()
        )
        covered_columns = sorted(col for col in active_cols if col in column_names)
        covered_cells = total_rows * len(covered_columns)

    if latest_run is not None:
        run_info = {
            'id': latest_run.pk,
            'started_at': latest_run.started_at.isoformat(),
            'completed_at': latest_run.completed_at.isoformat() if latest_run.completed_at else None,
            'total_issues': int(latest_run.summary.get('total_issues', 0)),
        }
        issues_qs = latest_run.issues.select_related('rule')

        distinct_flagged = set()
        for issue in issues_qs:
            status = str(issue.status)
            issues_by_status[status] = issues_by_status.get(status, 0) + 1
            if status != IssueStatus.IGNORED:
                distinct_flagged.add((issue.row_number, issue.column_name))
                issues_by_column[issue.column_name] = issues_by_column.get(issue.column_name, 0) + 1
                rule_type = str(issue.rule.rule_type) if issue.rule else 'deleted_rule'
                issues_by_rule_type[rule_type] = issues_by_rule_type.get(rule_type, 0) + 1

        flagged_cells = len(distinct_flagged)
        if covered_cells > 0:
            # Also restrict numerator to covered columns if desired; clamp to [0, 1].
            covered_flagged = sum(
                1 for _, col_name in distinct_flagged if col_name in covered_columns
            )
            validity = _clamp(1.0 - (covered_flagged / covered_cells))

    if validity is None:
        score = round(100.0 * ((4.0 / 7.0) * completeness + (3.0 / 7.0) * uniqueness), 1)
        is_provisional = True
    else:
        score = round(100.0 * (0.4 * completeness + 0.3 * validity + 0.3 * uniqueness), 1)
        is_provisional = False

    return {
        'score': score,
        'is_provisional': is_provisional,
        'completeness': round(completeness, 4),
        'completeness_pct': round(completeness * 100, 1),
        'uniqueness': round(uniqueness, 4),
        'uniqueness_pct': round(uniqueness * 100, 1),
        'validity': round(validity, 4) if validity is not None else None,
        'validity_pct': round(validity * 100, 1) if validity is not None else None,
        'flagged_cells': int(flagged_cells),
        'covered_columns': covered_columns,
        'covered_cells': int(covered_cells),
        'latest_run': run_info,
        'issues_by_column': issues_by_column,
        'issues_by_rule_type': issues_by_rule_type,
        'issues_by_status': issues_by_status,
        'formula_note': (
            'Internal DataClinic assessment (not a universal standard): '
            'Q = 100 * (0.4*C + 0.3*V + 0.3*U). Ignored issues are excluded from V. '
            'When no completed run or active rule covers the dataset, V is not assessed '
            'and the provisional score rescales C (4/7) and U (3/7).'
        ),
    }


def build_dataset_report(dataset):
    """Build the full quality report JSON for a Dataset."""
    df = load_dataframe(dataset)
    profile = profile_dataframe(df)
    score_data = compute_quality_score(profile, dataset=dataset)
    return {
        'dataset': {
            'id': dataset.pk,
            'name': dataset.name,
            'uploaded_at': dataset.uploaded_at.isoformat(),
            'row_count': profile['row_count'],
            'column_count': profile['column_count'],
        },
        'profile': profile,
        'score': score_data,
    }
