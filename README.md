# DataClinic

**DataClinic** is a Django and Pandas web platform for inspecting, profiling, validating, reviewing, cleaning, and exporting CSV datasets. Built for students, researchers, and data analysts, it guides users through a complete, non-destructive quality workflow:

**Upload CSV → Preview → Profile → Configure Rules → Run Validation → Review Issues → Clean Data → Report & Export**

---

## Distinctiveness and Complexity

DataClinic is neither a social network nor an e-commerce platform. There is no public feed, follow graph, liking mechanism, shopping cart, or payment flow. Instead, every dataset is private to the user who uploaded it, and the application is centered on an end-to-end **tabular data-quality processing engine**.

At the core of the backend is a decoupled **Pandas processing layer** inside `datasets/services/`, completely separated from Django views so that every operation is deterministic, testable, and reusable across both server-rendered pages and JSON API endpoints. CSV files are always loaded with `dtype=str` and `keep_default_na=False` so that leading zeros (such as student IDs like `00101`), decimal precision, and blanks remain faithful to the original file rather than being coerced by Pandas defaults. A single shared helper, `is_missing()`, defines missing values consistently across profiling, validation, cleaning, and scoring as empty or whitespace-only cells after stripping.

The **rule validation engine** (`datasets/services/validation.py`) implements a dispatcher mapping six explicit `ValidationRule.RuleType` choices (`required`, `unique`, `email_format`, `numeric_range`, `date_format`, `allowed_values`) to specialized checker functions sharing one contract. Each rule stores configuration parameters as JSON and is validated server-side before saving (verifying column membership, finite numeric bounds with `min <= max`, non-empty `strftime` directives, non-empty allowed-value lists, and rejecting identical duplicate active rules). The engine handles subtle edge cases deliberately: `unique` flags *every* occurrence of a repeated non-missing value (`keep=False`); `numeric_range` flags both out-of-range values and non-numeric strings; `date_format` enforces strict round-trip `strftime` matching so invalid calendar dates or loose formats like `2026-1-5` against `%Y-%m-%d` are caught; and issues are inserted in batches with `bulk_create` alongside a per-rule safety cap (`MAX_ISSUES_PER_RULE = 1000`).

Rather than treating data quality as a single mutable table, DataClinic implements a **persistent audit trail** across six related models (`Dataset`, `DatasetColumn`, `ValidationRule`, `ValidationRun`, `ValidationIssue`, and `IssueReview`). Validation runs are never overwritten or deleted when rules are re-run, and `ValidationIssue.rule` uses `on_delete=models.SET_NULL` so historical issue records survive even after a rule is deleted. `IssueReview.reviewer` similarly uses `SET_NULL`, preserving review history if an account is removed, while deleting a `Dataset` cleanly cascades across its dependent rows and removes its CSV file from disk. Each issue review runs inside `transaction.atomic()` to insert an `IssueReview` log row and update `ValidationIssue.status` together.

**Selective data cleaning** (`datasets/services/cleaning.py`) is stateless and non-destructive: operations always run on a deep copy of the original DataFrame in a fixed, predictable order (`replace` → `fill` → `exclude` → `deduplicate`). DataFrame indices store original 1-based row numbers throughout, ensuring row exclusions remain accurate even when combined with other transformations. Users must preview before-and-after row counts, cell change counts, operation logs, and a sample diff before confirming and downloading the cleaned CSV; the original uploaded file on disk is never modified.

**Quality scoring** (`datasets/services/scoring.py`) computes DataClinic's internal assessment (`Q = 100 * (0.4*C + 0.3*V + 0.3*U)`) with exact, documented denominators and zero-division guards. On the frontend, modular vanilla JavaScript files under `static/js/` drive dynamic rule parameter forms, Fetch API CRUD calls with CSRF protection (`X-CSRFToken`), asynchronous validation execution with spinners, inline issue filtering/pagination/review, cleaning previews, and responsive Chart.js bar charts—all using `textContent` DOM construction to avoid XSS from untrusted CSV cell values. Access control is enforced on every view and API endpoint via `@login_required` and ownership-scoped queries (chaining `issue → run → dataset → owner` and returning `404` rather than leaking existence).

---

## Project Structure & File Descriptions

- **`config/settings.py`** — Django configuration including installed apps (`accounts`, `datasets`), template/static/media paths, `AUTH` redirects, Bootstrap `MESSAGE_TAGS`, and `MAX_UPLOAD_SIZE_MB = 10`.
- **`config/urls.py`** — Root URL routing for the landing page, Django admin, `/accounts/`, `/datasets/`, `/api/`, and development media serving.
- **`accounts/views.py` & `accounts/urls.py`** — Registration (`UserCreationForm` with automatic login), built-in `LoginView` (`redirect_authenticated_user=True`), and POST-only `LogoutView`.
- **`datasets/models.py`** — Six models (`Dataset`, `DatasetColumn`, `ValidationRule`, `ValidationRun`, `ValidationIssue`, `IssueReview`), module-level `IssueStatus` choices, `RuleType` and `DetectedType` `TextChoices`, unique column constraint on `(dataset, name)`, and composite index on `(run, status)`.
- **`datasets/admin.py`** — Registers all six models with `list_display`, `list_select_related`, `list_filter`, and `search_fields`.
- **`datasets/forms.py`** — `DatasetUploadForm` validating `.csv` extension, upload size, UTF-8 CSV parsing via Pandas, non-empty data, `seek(0)` pointer reset, and caching `row_count` / `column_count`.
- **`datasets/services/profiling.py`** — `load_dataframe()`, `is_missing()`, column type detection (`numeric` → `date` → `boolean` → `text` at a 95% threshold), numeric descriptive statistics using plain Python types, `profile_dataframe()`, and `sync_dataset_profile()`.
- **`datasets/services/validation.py`** — Server-side rule parameter validation, `RULE_DISPATCHER` with six checker functions, `validate_dataframe()`, and `execute_validation_run()` with `bulk_create`, capping, and `failed` status handling on exceptions.
- **`datasets/services/cleaning.py`** — `validate_operations()` and `apply_cleaning_operations()` applying `replace`, `fill`, `exclude`, and `deduplicate` on a copy while preserving 1-based original row indices.
- **`datasets/services/scoring.py`** — `compute_quality_score()` and `build_dataset_report()` implementing the documented `C`/`V`/`U` formula and provisional rescaling when validity is not yet assessed.
- **`datasets/views.py` & `datasets/urls.py`** — HTML views for library, upload, preview (25 rows/page), delete (POST-only with disk cleanup), profile, rules, validation history, run detail, cleaning, quality report, and CSV export (`GET /datasets/<id>/export/`).
- **`datasets/api_views.py` & `datasets/api_urls.py`** — JSON API endpoints under `/api/` for datasets, preview, profile, rules (list/create/toggle/delete), validation runs, filtered/paginated issues, atomic issue review, cleaning preview/confirm, and report chart data.
- **`templates/`** — Mobile-responsive Bootstrap 5 templates extending `templates/base.html`: landing page, auth pages, dataset workflow sub-navigation (`datasets/_nav.html`), library with confirmation modal, upload, preview, profile, rules, validation history, run detail with review notes modal, cleaning builder, and quality report (`reports/report.html`).
- **`static/css/styles.css`** — Custom styling for preview tables, elevated cards, responsive Chart.js containers, and mobile sub-navigation.
- **`static/js/`** — Modular scripts: `common.js` (CSRF token, `fetchJson` error handling, safe `createEl` helpers), `profile.js`, `rules.js`, `validation.js`, `cleaning.js`, and `report.js`.
- **`sample_data/`** — Ready-to-upload CSV files (`students_dirty.csv` with deliberate quality defects and `orders_sample.csv`) for quick evaluation.
- **`tests/`** — Automated Django `TestCase` suite: `test_upload.py`, `test_profiling.py`, `test_validation.py`, `test_cleaning.py`, `test_scoring.py`, and `test_api_ownership.py`.

---

## How to Run Locally

```bash
# 1. Create and activate a virtual environment
python -m venv venv
# Windows (PowerShell):
venv\Scripts\Activate.ps1
# macOS / Linux:
source venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Apply database migrations
python manage.py migrate

# 4. (Optional) Create an admin user
python manage.py createsuperuser

# 5. Start the development server
python manage.py runserver
```

Open `http://127.0.0.1:8000/` in your browser, register an account, and upload either file in `sample_data/` to explore the full workflow.

To run the automated test suite:

```bash
python manage.py test tests
```

---

## Additional Information for Staff

- **Blank-handling policy:** Only the `required` rule flags empty or whitespace-only cells. All other five rules (`unique`, `email_format`, `numeric_range`, `date_format`, `allowed_values`) skip blank values so a single empty cell is not reported multiple times.
- **Row-numbering convention:** Row `1` is always the first data row (the CSV header is not counted). This convention is identical across preview, validation issues, cleaning exclusions, and documentation.
- **Allowed-values matching:** Values are trimmed of leading/trailing whitespace and compared case-sensitively.
- **Quality score definition:** The score is an internal DataClinic assessment (not a universal standard):
  - **C (Completeness):** non-missing cells / total cells.
  - **U (Uniqueness):** `1 - (duplicate rows / total rows)`.
  - **V (Validity):** `1 - (distinct non-ignored (row, column) cells flagged in the latest completed run / (total_rows * number of columns covered by at least one active rule))`. Ignored issues are excluded so dismissed false positives do not penalize the score. When no completed run or active rule covers the dataset, `V` is shown as not assessed and a **provisional** score rescales `C` (`4/7`) and `U` (`3/7`).
- **Known limitations:**
  - Supports UTF-8 CSV files only (up to `MAX_UPLOAD_SIZE_MB`, default `10 MB`).
  - Profiling, validation, and cleaning execute synchronously (no background job queue).
  - Cleaned CSV export preserves exact string values without modifying cells starting with spreadsheet formula characters (`=`, `+`, `-`, `@`).
  - Validation issues are capped at `1,000` per rule per run; when triggered, the run summary marks `"capped": true`.
