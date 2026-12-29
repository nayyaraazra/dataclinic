import math
from datetime import datetime

import pandas as pd

from datasets.models import DatasetColumn

TYPE_DETECTION_THRESHOLD = 0.95
DATE_FORMATS = (
    '%Y-%m-%d',
    '%Y/%m/%d',
    '%d-%m-%Y',
    '%d/%m/%Y',
    '%m-%d-%Y',
    '%m/%d/%Y',
    '%Y-%m-%d %H:%M:%S',
)
BOOLEAN_VALUES = {'true', 'false', 'yes', 'no', 'y', 'n', 't', 'f'}


def load_dataframe(dataset):
    """Load a Dataset CSV as strings without implicit NA coercion."""
    df = pd.read_csv(dataset.file.path, dtype=str, keep_default_na=False)
    # Row 1 is the first data row (header not counted).
    df.index = range(1, len(df) + 1)
    return df


def is_missing(series):
    """Return boolean Series: True where value is empty or whitespace-only."""
    return series.astype(str).str.strip() == ''


def _to_plain_number(value):
    if value is None:
        return None
    val = float(value)
    if math.isnan(val) or math.isinf(val):
        return None
    return round(val, 4)


def _matches_date_format(value):
    for fmt in DATE_FORMATS:
        try:
            datetime.strptime(value, fmt)
            return True
        except ValueError:
            continue
    return False


def detect_column_type(series, threshold=TYPE_DETECTION_THRESHOLD):
    """Detect column type using priority: numeric -> date -> boolean -> text."""
    missing_mask = is_missing(series)
    non_missing = series.loc[~missing_mask].astype(str).str.strip()
    total = len(non_missing)
    if total == 0:
        return DatasetColumn.DetectedType.TEXT

    # 1. Numeric
    numeric_vals = pd.to_numeric(non_missing, errors='coerce')
    if int(numeric_vals.notna().sum()) / total >= threshold:
        return DatasetColumn.DetectedType.NUMERIC

    # 2. Date (checked strictly against known formats)
    date_matches = sum(1 for val in non_missing if _matches_date_format(val))
    if date_matches / total >= threshold:
        return DatasetColumn.DetectedType.DATE

    # 3. Boolean
    bool_matches = int(non_missing.str.lower().isin(BOOLEAN_VALUES).sum())
    if bool_matches / total >= threshold:
        return DatasetColumn.DetectedType.BOOLEAN

    return DatasetColumn.DetectedType.TEXT


def compute_numeric_stats(series):
    """Compute descriptive statistics for a numeric column using plain Python types."""
    missing_mask = is_missing(series)
    non_missing = series.loc[~missing_mask].astype(str).str.strip()
    numeric_vals = pd.to_numeric(non_missing, errors='coerce').dropna()
    if numeric_vals.empty:
        return None

    return {
        'count': int(numeric_vals.count()),
        'mean': _to_plain_number(numeric_vals.mean()),
        'std': _to_plain_number(numeric_vals.std()) if len(numeric_vals) > 1 else 0.0,
        'min': _to_plain_number(numeric_vals.min()),
        'q25': _to_plain_number(numeric_vals.quantile(0.25)),
        'median': _to_plain_number(numeric_vals.quantile(0.50)),
        'q75': _to_plain_number(numeric_vals.quantile(0.75)),
        'max': _to_plain_number(numeric_vals.max()),
    }


def profile_dataframe(df):
    """Build a JSON-serializable profile dictionary from a string-loaded DataFrame."""
    row_count = int(len(df))
    column_count = int(len(df.columns))

    if row_count > 0 and column_count > 0:
        normalized = df.apply(lambda col: col.astype(str).str.strip())
        duplicate_rows = int(normalized.duplicated(keep='first').sum())
    else:
        duplicate_rows = 0

    columns = []
    total_missing = 0
    numeric_stats = {}

    for col_name in df.columns:
        series = df[col_name]
        missing_mask = is_missing(series)
        missing_count = int(missing_mask.sum())
        total_missing += missing_count

        non_missing_stripped = series.loc[~missing_mask].astype(str).str.strip()
        unique_count = int(non_missing_stripped.nunique())
        detected_type = detect_column_type(series)

        col_entry = {
            'name': str(col_name),
            'detected_type': str(detected_type),
            'missing_count': missing_count,
            'missing_pct': round((missing_count / row_count) * 100, 1) if row_count > 0 else 0.0,
            'unique_count': unique_count,
        }
        columns.append(col_entry)

        if detected_type == DatasetColumn.DetectedType.NUMERIC:
            stats = compute_numeric_stats(series)
            if stats is not None:
                numeric_stats[str(col_name)] = stats

    return {
        'row_count': row_count,
        'column_count': column_count,
        'total_missing': int(total_missing),
        'total_cells': int(row_count * column_count),
        'duplicate_rows': duplicate_rows,
        'columns': columns,
        'numeric_stats': numeric_stats,
    }


def sync_dataset_profile(dataset):
    """Load a dataset CSV, profile it, and update Dataset & DatasetColumn rows."""
    df = load_dataframe(dataset)
    profile = profile_dataframe(df)

    active_names = []
    for col in profile['columns']:
        active_names.append(col['name'])
        DatasetColumn.objects.update_or_create(
            dataset=dataset,
            name=col['name'],
            defaults={
                'detected_type': col['detected_type'],
                'missing_count': col['missing_count'],
                'unique_count': col['unique_count'],
            },
        )

    dataset.columns.exclude(name__in=active_names).delete()
    if dataset.row_count != profile['row_count'] or dataset.column_count != profile['column_count']:
        dataset.row_count = profile['row_count']
        dataset.column_count = profile['column_count']
        dataset.save(update_fields=['row_count', 'column_count'])

    return profile
