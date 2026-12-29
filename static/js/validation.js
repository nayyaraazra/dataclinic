window.DataClinicIssues = (function () {
  const { fetchJson, showAlert, hideAlert, replaceUrlId, createEl } = window.DataClinic;

  let config = {};
  let currentPage = 1;
  let activeIssueId = null;
  let reviewModal = null;

  function buildUrl(page) {
    const params = new URLSearchParams();
    params.set('page', String(page));

    const status = document.getElementById('filterStatus').value;
    const column = document.getElementById('filterColumn').value;
    const ruleType = document.getElementById('filterRuleType').value;

    if (status) params.set('status', status);
    if (column) params.set('column', column);
    if (ruleType) params.set('rule_type', ruleType);
    return `${config.issuesUrl}?${params.toString()}`;
  }

  function renderIssues(data) {
    const tbody = document.getElementById('issuesTableBody');
    const infoEl = document.getElementById('issuesPaginationInfo');
    const prevBtn = document.getElementById('prevPageBtn');
    const nextBtn = document.getElementById('nextPageBtn');

    tbody.innerHTML = '';
    const issues = data.issues || [];

    infoEl.textContent = `${data.total_issues} issue(s) • Page ${data.page} of ${data.total_pages}`;
    prevBtn.disabled = !data.has_previous;
    nextBtn.disabled = !data.has_next;

    if (issues.length === 0) {
      const tr = createEl('tr');
      tr.appendChild(
        createEl('td', { colspan: '6', className: 'text-center text-muted py-4' }, 'No issues match the current filters.')
      );
      tbody.appendChild(tr);
      return;
    }

    issues.forEach((issue) => {
      const tr = createEl('tr');
      tr.appendChild(createEl('td', { className: 'text-end small text-muted' }, String(issue.row_number)));
      tr.appendChild(createEl('td', { className: 'fw-medium' }, issue.column_name));
      tr.appendChild(createEl('td', { className: 'small' }, issue.rule_type_label));

      const valTd = createEl('td', { className: 'small', title: issue.original_value });
      valTd.textContent = issue.original_value === '' ? '— (blank)' : issue.original_value;
      tr.appendChild(valTd);

      tr.appendChild(createEl('td', { className: 'small', title: issue.message }, issue.message));

      const statusTd = createEl('td');
      const wrap = createEl('div', { className: 'd-flex align-items-center gap-1' });
      const select = createEl('select', { className: 'form-select form-select-sm' });
      config.statuses.forEach((st) => {
        const opt = createEl('option', { value: st.value }, st.label);
        if (st.value === issue.status) opt.selected = true;
        select.appendChild(opt);
      });
      select.addEventListener('change', () => submitReview(issue.id, select.value, ''));

      const noteBtn = createEl(
        'button',
        { type: 'button', className: 'btn btn-outline-secondary btn-sm', title: 'Add review note' },
        'Note'
      );
      noteBtn.addEventListener('click', () => {
        activeIssueId = issue.id;
        document.getElementById('reviewActionSelect').value = select.value;
        document.getElementById('reviewNotesInput').value = '';
        reviewModal.show();
      });

      wrap.appendChild(select);
      wrap.appendChild(noteBtn);
      statusTd.appendChild(wrap);
      tr.appendChild(statusTd);

      tbody.appendChild(tr);
    });
  }

  async function loadIssues(page = 1) {
    const alertEl = document.getElementById('issuesAlert');
    currentPage = page;
    try {
      const data = await fetchJson(buildUrl(page));
      renderIssues(data);
    } catch (err) {
      showAlert(alertEl, err.message, 'danger');
    }
  }

  async function submitReview(issueId, status, notes) {
    const alertEl = document.getElementById('issuesAlert');
    hideAlert(alertEl);
    try {
      await fetchJson(replaceUrlId(config.reviewUrlTemplate, issueId), {
        method: 'POST',
        body: JSON.stringify({ status, notes }),
      });
      showAlert(alertEl, `Issue #${issueId} marked as "${status}".`, 'success');
      await loadIssues(currentPage);
    } catch (err) {
      showAlert(alertEl, err.message, 'danger');
    }
  }

  function init(cfg) {
    config = cfg;
    reviewModal = new bootstrap.Modal(document.getElementById('reviewNotesModal'));

    ['filterStatus', 'filterColumn', 'filterRuleType'].forEach((id) => {
      document.getElementById(id).addEventListener('change', () => loadIssues(1));
    });

    document.getElementById('clearFiltersBtn').addEventListener('click', () => {
      document.getElementById('filterStatus').value = '';
      document.getElementById('filterColumn').value = '';
      document.getElementById('filterRuleType').value = '';
      loadIssues(1);
    });

    document.getElementById('prevPageBtn').addEventListener('click', () => {
      if (currentPage > 1) loadIssues(currentPage - 1);
    });
    document.getElementById('nextPageBtn').addEventListener('click', () => loadIssues(currentPage + 1));

    document.getElementById('saveReviewBtn').addEventListener('click', async () => {
      if (!activeIssueId) return;
      const status = document.getElementById('reviewActionSelect').value;
      const notes = document.getElementById('reviewNotesInput').value.trim();
      reviewModal.hide();
      await submitReview(activeIssueId, status, notes);
      activeIssueId = null;
    });

    loadIssues(1);
  }

  return { init };
})();
