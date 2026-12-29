import pandas as pd

from datasets.services.profiling import is_missing

OPERATION_ORDER = ('replace', 'fill', 'exclude', 'deduplicate')
SAMPLE_LIMIT = 20


def validate_operations(operations, valid_columns):
    """Validate and normalize cleaning operations posted by the user.

    Returns (normalized_ops_list, error_message_or_none).
    """
    if not isinstance(operations, list):
        return None, 'Operations must be provided as a list.'

    valid_col_set = set(valid_columns)
    normalized = []

    for op in operations:
        if not isinstance(op, dict):
            return None, 'Each operation must be an object.'
        op_type = str(op.get('type', '')).strip()

        if op_type == 'replace':
            column = str(op.get('column', '')).strip()
            if column not in valid_col_set:
                return None, f'Invalid column for replace: "{column}".'
            old_value = str(op.get('old_value', ''))
            new_value = str(op.get('new_value', ''))
            normalized.append({
                'type': 'replace',
                'column': column,
                'old_value': old_value,
                'new_value': new_value,
            })

        elif op_type == 'fill':
            column = str(op.get('column', '')).strip()
            if column not in valid_col_set:
                return None, f'Invalid column for fill missing values: "{column}".'
            fill_value = str(op.get('value', ''))
            normalized.append({
                'type': 'fill',
                'column': column,
                'value': fill_value,
            })

        elif op_type == 'exclude':
            raw_rows = op.get('rows', [])
            if isinstance(raw_rows, str):
                raw_rows = [part.strip() for part in raw_rows.split(',') if part.strip()]
            if not isinstance(raw_rows, list):
                return None, 'Rows to exclude must be a list of positive integers.'
            row_numbers = []
            seen = set()
            for item in raw_rows:
                try:
                    num = int(item)
                    if num < 1:
                        raise ValueError
                except (TypeError, ValueError):
                    return None, f'Invalid row number for exclusion: "{item}".'
                if num not in seen:
                    row_numbers.append(num)
                    seen.add(num)
            if not row_numbers:
                return None, 'Provide at least one row number to exclude.'
            normalized.append({
                'type': 'exclude',
                'rows': sorted(row_numbers),
            })

        elif op_type == 'deduplicate':
            raw_subset = op.get('columns') or []
            if isinstance(raw_subset, str):
                raw_subset = [part.strip() for part in raw_subset.split(',') if part.strip()]
            if not isinstance(raw_subset, list):
                return None, 'Deduplicate columns must be a list.'
            subset = [str(c).strip() for c in raw_subset if str(c).strip()]
            for col in subset:
                if col not in valid_col_set:
                    return None, f'Invalid column for remove duplicates: "{col}".'
            normalized.append({
                'type': 'deduplicate',
                'columns': subset,
            })

        else:
            return None, f'Unsupported cleaning operation: "{op_type}".'

    return normalized, None


def apply_cleaning_operations(df, operations):
    """Apply cleaning operations to a copy of df in fixed order:
    1. replace -> 2. fill -> 3. exclude -> 4. deduplicate

    Preserves 1-based original row numbers as df.index throughout so
    'exclude' always targets the original row numbers.
    Returns (cleaned_df, report_dict).
    """
    working = df.copy(deep=True)
    if not isinstance(working.index, pd.RangeIndex) or working.index.start != 1:
        working.index = range(1, len(working) + 1)

    rows_before = int(len(working))
    cells_changed = 0
    rows_excluded = 0
    duplicates_removed = 0
    operation_logs = []
    sample_changes = []

    def _record_sample(row_num, col_name, before_val, after_val, op_type):
        if len(sample_changes) < SAMPLE_LIMIT:
            sample_changes.append({
                'row_number': int(row_num),
                'column': str(col_name),
                'before': str(before_val),
                'after': str(after_val),
                'operation': op_type,
            })

    # Group operations in the fixed deterministic order
    by_type = {op_type: [] for op_type in OPERATION_ORDER}
    for op in operations:
        op_type = op.get('type')
        if op_type in by_type:
            by_type[op_type].append(op)

    # 1. Replace values
    for op in by_type['replace']:
        col = op['column']
        old_val = op['old_value']
        new_val = op['new_value']
        mask = working[col].astype(str) == old_val
        affected = int(mask.sum())
        if affected > 0:
            for row_num in working.index[mask][:SAMPLE_LIMIT]:
                _record_sample(row_num, col, old_val, new_val, 'replace')
            working.loc[mask, col] = new_val
            cells_changed += affected
        operation_logs.append({
            'type': 'replace',
            'summary': f'Replaced "{old_val}" with "{new_val}" in "{col}" ({affected} cell(s)).',
            'affected': affected,
        })

    # 2. Fill missing values
    for op in by_type['fill']:
        col = op['column']
        fill_val = op['value']
        mask = is_missing(working[col])
        affected = int(mask.sum())
        if affected > 0:
            for row_num in working.index[mask][:SAMPLE_LIMIT]:
                _record_sample(row_num, col, working.at[row_num, col], fill_val, 'fill')
            working.loc[mask, col] = fill_val
            cells_changed += affected
        operation_logs.append({
            'type': 'fill',
            'summary': f'Filled missing values in "{col}" with "{fill_val}" ({affected} cell(s)).',
            'affected': affected,
        })

    # 3. Exclude rows (by original 1-based row number index label)
    for op in by_type['exclude']:
        target_rows = [r for r in op['rows'] if r in working.index]
        affected = len(target_rows)
        if affected > 0:
            for row_num in target_rows[:SAMPLE_LIMIT]:
                _record_sample(row_num, '(row)', 'kept', 'excluded', 'exclude')
            working = working.drop(index=target_rows)
            rows_excluded += affected
        operation_logs.append({
            'type': 'exclude',
            'summary': f'Excluded {affected} row(s) by original row number.',
            'affected': affected,
        })

    # 4. Remove duplicates (keep first occurrence)
    for op in by_type['deduplicate']:
        subset = op.get('columns') or None
        if subset:
            dup_mask = working.duplicated(subset=subset, keep='first')
            label = ', '.join(subset)
        else:
            dup_mask = working.duplicated(keep='first')
            label = 'all columns'
        affected = int(dup_mask.sum())
        if affected > 0:
            for row_num in working.index[dup_mask][:SAMPLE_LIMIT]:
                _record_sample(row_num, '(duplicate)', 'kept', 'removed', 'deduplicate')
            working = working.loc[~dup_mask]
            duplicates_removed += affected
        operation_logs.append({
            'type': 'deduplicate',
            'summary': f'Removed {affected} duplicate row(s) based on {label}.',
            'affected': affected,
        })

    rows_after = int(len(working))
    report = {
        'operation_order': list(OPERATION_ORDER),
        'rows_before': rows_before,
        'rows_after': rows_after,
        'cells_changed': int(cells_changed),
        'rows_excluded': int(rows_excluded),
        'duplicates_removed': int(duplicates_removed),
        'operation_logs': operation_logs,
        'sample_changes': sample_changes,
    }
    return working, report
