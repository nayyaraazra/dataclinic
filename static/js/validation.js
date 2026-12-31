window.DataClinicIssues = (function () {
  const { fetchJson, showAlert, hideAlert, replaceUrlId, createEl } = window.DataClinic;

  let config = {};
  let currentPage = 1;
  let currentIssues = [];
  let lastTotalMatched = 0;
  let selectedIds = new Set();
  let selectAllMatching = false;
  let activeIssueId = null;
  let reviewModal = null;
  let bulkModal = null;
  let valueDebounceTimer = null;

  function getFilters() {
    return {
      status: document.getElementById('filterStatus').value,
      column: document.getElementById('filterColumn').value,
      rule_type: document.getElementById('filterRuleType').value,
      value: document.getElementById('filterValue').value.trim(),
    };
  }

  function getTargetStatusLabel(value) {
    const found = (config.statuses || []).find((st) => st.value === value);
    return found ? found.label : value;
  }

  function getStatusBadgeClass(status) {
    if (status === 'resolved') return 'badge text-bg-success';
    if (status === 'reviewed') return 'badge text-bg-primary';
    if (status === 'ignored') return 'badge text-bg-secondary';
    return 'badge text-bg-warning';
  }

  function updateSummaryCards(counts) {
    if (!counts) return;
    document.getElementById('countTotal').textContent = String(counts.total ?? 0);
    document.getElementById('countPending').textContent = String(counts.pending ?? 0);
    document.getElementById('countReviewed').textContent = String(counts.reviewed ?? 0);
    document.getElementById('countResolved').textContent = String(counts.resolved ?? 0);
    document.getElementById('countIgnored').textContent = String(counts.ignored ?? 0);
  }

  function getEffectiveSelectionCount() {
    return selectAllMatching ? lastTotalMatched : selectedIds.size;
  }

  function updateSelectionUI() {
    const bar = document.getElementById('selectionBar');
    const countLabel = document.getElementById('selectionCountLabel');
    const selectAllLink = document.getElementById('selectAllMatchingBtn');
    const headerCb = document.getElementById('selectPageCheckbox');

    const count = getEffectiveSelectionCount();
    if (count > 0) {
      bar.classList.remove('d-none');
      countLabel.textContent = selectAllMatching
        ? `All ${count} matching issue${count === 1 ? '' : 's'} selected`
        : `${count} selected`;

      if (!selectAllMatching && lastTotalMatched > selectedIds.size) {
        selectAllLink.classList.remove('d-none');
        selectAllLink.textContent = `Select all ${lastTotalMatched} issues matching the current filters`;
      } else {
        selectAllLink.classList.add('d-none');
        selectAllLink.textContent = '';
      }
    } else {
      bar.classList.add('d-none');
      selectAllLink.classList.add('d-none');
    }

    // Update header checkbox state (checked / indeterminate / unchecked)
    if (currentIssues.length === 0) {
      headerCb.checked = false;
      headerCb.indeterminate = false;
      headerCb.disabled = true;
    } else {
      headerCb.disabled = false;
      const pageSelectedCount = currentIssues.filter((i) => selectAllMatching || selectedIds.has(i.id)).length;
      headerCb.checked = pageSelectedCount === currentIssues.length;
      headerCb.indeterminate = pageSelectedCount > 0 && pageSelectedCount < currentIssues.length;
    }
  }

  function clearSelection() {
    selectedIds.clear();
    selectAllMatching = false;
    document.querySelectorAll('.issue-row-cb').forEach((cb) => {
      cb.checked = false;
    });
    updateSelectionUI();
  }

  function describeActiveFilters() {
    const f = getFilters();
    const parts = [];
    if (f.status) parts.push(`status: ${getTargetStatusLabel(f.status)}`);
    if (f.column) parts.push(`column: ${f.column}`);
    if (f.rule_type) parts.push(`rule: ${f.rule_type === 'deleted' ? '(deleted rule)' : f.rule_type}`);
    if (f.value !== '') parts.push(`value contains "${f.value}"`);
    return parts.length > 0 ? `Filters: ${parts.join(', ')}.` : 'All matching issues in this run.';
  }

  function buildUrl(page) {
    const params = new URLSearchParams();
    params.set('page', String(page));

    const f = getFilters();
    if (f.status) params.set('status', f.status);
    if (f.column) params.set('column', f.column);
    if (f.rule_type) params.set('rule_type', f.rule_type);
    if (f.value !== '') params.set('value', f.value);
    return `${config.issuesUrl}?${params.toString()}`;
  }

  function renderIssues(data) {
    const tbody = document.getElementById('issuesTableBody');
    const infoEl = document.getElementById('issuesPaginationInfo');
    const prevBtn = document.getElementById('prevPageBtn');
    const nextBtn = document.getElementById('nextPageBtn');

    tbody.innerHTML = '';
    currentIssues = data.issues || [];
    lastTotalMatched = Number(data.total_issues || 0);

    updateSummaryCards(data.status_counts);

    infoEl.textContent = `${lastTotalMatched} issue(s) • Page ${data.page} of ${data.total_pages}`;
    prevBtn.disabled = !data.has_previous;
    nextBtn.disabled = !data.has_next;

    if (currentIssues.length === 0) {
      const tr = createEl('tr');
      tr.appendChild(
        createEl('td', { colspan: '7', className: 'text-center text-muted py-4' }, 'No issues match the current filters.')
      );
      tbody.appendChild(tr);
      updateSelectionUI();
      return;
    }

    currentIssues.forEach((issue) => {
      const tr = createEl('tr', { dataset: { issueId: String(issue.id) } });

      // Checkbox cell
      const cbTd = createEl('td', { className: 'text-center' });
      const cb = createEl('input', {
        type: 'checkbox',
        className: 'form-check-input issue-row-cb',
        'aria-label': `Select issue on row ${issue.row_number}, column ${issue.column_name}`,
      });
      cb.checked = selectAllMatching || selectedIds.has(issue.id);
      cb.addEventListener('change', () => {
        if (selectAllMatching) {
          // Dropping from "all matching" to explicit page set
          selectAllMatching = false;
          currentIssues.forEach((item) => selectedIds.add(item.id));
        }
        if (cb.checked) {
          selectedIds.add(issue.id);
        } else {
          selectedIds.delete(issue.id);
        }
        updateSelectionUI();
      });
      cbTd.appendChild(cb);
      tr.appendChild(cbTd);

      tr.appendChild(createEl('td', { className: 'text-end small text-muted' }, String(issue.row_number)));
      tr.appendChild(createEl('td', { className: 'fw-medium' }, issue.column_name));

      const ruleTd = createEl('td', {
        className: issue.rule_id ? 'small' : 'small text-muted fst-italic',
      }, issue.rule_type_label);
      tr.appendChild(ruleTd);

      const valTd = createEl('td', { className: 'small', title: issue.original_value });
      valTd.textContent = issue.original_value === '' ? '— (blank)' : issue.original_value;
      tr.appendChild(valTd);

      tr.appendChild(createEl('td', { className: 'small', title: issue.message }, issue.message));

      const statusTd = createEl('td');
      const wrap = createEl('div', { className: 'd-flex align-items-center gap-1' });
      const badge = createEl(
        'span',
        { className: `${getStatusBadgeClass(issue.status)} issue-status-badge me-1 d-none d-xl-inline-block` },
        getTargetStatusLabel(issue.status)
      );
      const select = createEl('select', { className: 'form-select form-select-sm issue-status-select' });
      config.statuses.forEach((st) => {
        const opt = createEl('option', { value: st.value }, st.label);
        if (st.value === issue.status) opt.selected = true;
        select.appendChild(opt);
      });
      select.addEventListener('change', () => submitReview(issue.id, select.value, '', tr));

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

      wrap.appendChild(badge);
      wrap.appendChild(select);
      wrap.appendChild(noteBtn);
      statusTd.appendChild(wrap);
      tr.appendChild(statusTd);

      tbody.appendChild(tr);
    });

    updateSelectionUI();
  }

  function updateRowStatusUI(tr, newStatus) {
    if (!tr) return;
    const badge = tr.querySelector('.issue-status-badge');
    const select = tr.querySelector('.issue-status-select');
    if (badge) {
      badge.className = `${getStatusBadgeClass(newStatus)} issue-status-badge me-1 d-none d-xl-inline-block`;
      badge.textContent = getTargetStatusLabel(newStatus);
    }
    if (select) {
      select.value = newStatus;
    }
  }

  async function loadIssues(page = 1, preserveSelection = false) {
    const alertEl = document.getElementById('issuesAlert');
    currentPage = page;
    if (!preserveSelection) {
      selectedIds.clear();
      selectAllMatching = false;
    }
    try {
      const data = await fetchJson(buildUrl(page));
      renderIssues(data);
    } catch (err) {
      showAlert(alertEl, err.message, 'danger');
    }
  }

  async function submitReview(issueId, status, notes, trEl = null) {
    const alertEl = document.getElementById('issuesAlert');
    hideAlert(alertEl);
    try {
      const data = await fetchJson(replaceUrlId(config.reviewUrlTemplate, issueId), {
        method: 'POST',
        body: JSON.stringify({ status, notes }),
      });
      if (data.status_counts) {
        updateSummaryCards(data.status_counts);
      }
      const row = trEl || document.querySelector(`tr[data-issue-id="${issueId}"]`);
      if (data.issue && data.issue.status) {
        updateRowStatusUI(row, data.issue.status);
      }
      if (data.message) {
        showAlert(alertEl, data.message, 'success');
      } else {
        hideAlert(alertEl);
      }
      // Refresh if filtering by status so moved rows disappear accurately
      if (getFilters().status) {
        await loadIssues(currentPage, true);
      }
    } catch (err) {
      showAlert(alertEl, err.message, 'danger');
    }
  }

  function openBulkModal() {
    const count = getEffectiveSelectionCount();
    if (count === 0) return;
    const targetVal = document.getElementById('bulkTargetStatus').value;
    const targetLabel = getTargetStatusLabel(targetVal);
    const notes = document.getElementById('bulkBarNotes').value.trim();
    const noun = count === 1 ? 'issue' : 'issues';
    document.getElementById('bulkConfirmQuestion').textContent = `Mark ${count} ${noun} as ${targetLabel}?`;
    const scopeText = selectAllMatching
      ? describeActiveFilters()
      : `${count} explicitly selected ${noun} in this run.`;
    const noteText = notes ? ` Note: "${notes}".` : '';
    document.getElementById('bulkConfirmDetail').textContent =
      `${scopeText} Issues already set to ${targetLabel} will be skipped.${noteText}`;
    bulkModal.show();
  }

  async function executeBulkReview() {
    const alertEl = document.getElementById('issuesAlert');
    const confirmBtn = document.getElementById('confirmBulkReviewBtn');
    const spinner = document.getElementById('bulkSpinner');
    const targetVal = document.getElementById('bulkTargetStatus').value;
    const notes = document.getElementById('bulkBarNotes').value.trim();

    const payload = {
      status: targetVal,
      notes,
      select_all_matching: selectAllMatching,
    };
    if (selectAllMatching) {
      payload.filters = getFilters();
    } else {
      payload.issue_ids = Array.from(selectedIds);
    }

    hideAlert(alertEl);
    confirmBtn.disabled = true;
    spinner.classList.remove('d-none');

    try {
      const data = await fetchJson(config.bulkReviewUrl, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      bulkModal.hide();

      if (data.status_counts) {
        updateSummaryCards(data.status_counts);
      }

      // Update visible row badges/dropdowns without needing reload
      if (selectAllMatching) {
        currentIssues.forEach((issue) => {
          issue.status = targetVal;
          const tr = document.querySelector(`tr[data-issue-id="${issue.id}"]`);
          updateRowStatusUI(tr, targetVal);
        });
      } else {
        selectedIds.forEach((id) => {
          const item = currentIssues.find((i) => i.id === id);
          if (item) item.status = targetVal;
          const tr = document.querySelector(`tr[data-issue-id="${id}"]`);
          updateRowStatusUI(tr, targetVal);
        });
      }

      document.getElementById('bulkBarNotes').value = '';
      clearSelection();

      if (data.message) {
        showAlert(alertEl, data.message, 'success');
      } else {
        showAlert(alertEl, `No issues changed (all selected issues were already ${data.status_label}).`, 'info');
      }

      if (getFilters().status) {
        await loadIssues(1, false);
      }
    } catch (err) {
      bulkModal.hide();
      showAlert(alertEl, err.message, 'danger');
    } finally {
      confirmBtn.disabled = false;
      spinner.classList.add('d-none');
    }
  }

  function init(cfg) {
    config = cfg;
    reviewModal = new bootstrap.Modal(document.getElementById('reviewNotesModal'));
    bulkModal = new bootstrap.Modal(document.getElementById('bulkReviewModal'));

    ['filterStatus', 'filterColumn', 'filterRuleType'].forEach((id) => {
      document.getElementById(id).addEventListener('change', () => loadIssues(1, false));
    });

    document.getElementById('filterValue').addEventListener('input', () => {
      clearTimeout(valueDebounceTimer);
      valueDebounceTimer = setTimeout(() => loadIssues(1, false), 250);
    });

    document.getElementById('clearFiltersBtn').addEventListener('click', () => {
      document.getElementById('filterStatus').value = '';
      document.getElementById('filterColumn').value = '';
      document.getElementById('filterRuleType').value = '';
      document.getElementById('filterValue').value = '';
      loadIssues(1, false);
    });

    // Header "select all on this page" checkbox
    document.getElementById('selectPageCheckbox').addEventListener('change', (event) => {
      const checked = event.target.checked;
      selectAllMatching = false;
      currentIssues.forEach((issue) => {
        if (checked) {
          selectedIds.add(issue.id);
        } else {
          selectedIds.delete(issue.id);
        }
      });
      document.querySelectorAll('.issue-row-cb').forEach((cb) => {
        cb.checked = checked;
      });
      updateSelectionUI();
    });

    document.getElementById('selectAllMatchingBtn').addEventListener('click', () => {
      selectAllMatching = true;
      document.querySelectorAll('.issue-row-cb').forEach((cb) => {
        cb.checked = true;
      });
      updateSelectionUI();
    });

    document.getElementById('clearSelectionBtn').addEventListener('click', clearSelection);
    document.getElementById('bulkApplyBtn').addEventListener('click', openBulkModal);
    document.getElementById('confirmBulkReviewBtn').addEventListener('click', executeBulkReview);

    document.getElementById('prevPageBtn').addEventListener('click', () => {
      if (currentPage > 1) loadIssues(currentPage - 1, true);
    });
    document.getElementById('nextPageBtn').addEventListener('click', () => loadIssues(currentPage + 1, true));

    document.getElementById('saveReviewBtn').addEventListener('click', async () => {
      if (!activeIssueId) return;
      const status = document.getElementById('reviewActionSelect').value;
      const notes = document.getElementById('reviewNotesInput').value.trim();
      const id = activeIssueId;
      activeIssueId = null;
      reviewModal.hide();
      await submitReview(id, status, notes);
    });

    loadIssues(1, false);
  }

  return { init };
})();
