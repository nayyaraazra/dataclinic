from django.conf import settings
from django.db import models


class IssueStatus(models.TextChoices):
    PENDING = 'pending', 'Pending'
    REVIEWED = 'reviewed', 'Reviewed'
    RESOLVED = 'resolved', 'Resolved'
    IGNORED = 'ignored', 'Ignored'


class Dataset(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='datasets',
    )
    name = models.CharField(max_length=200)
    file = models.FileField(upload_to='datasets/')
    uploaded_at = models.DateTimeField(auto_now_add=True)
    row_count = models.PositiveIntegerField(default=0)
    column_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return self.name


class DatasetColumn(models.Model):
    class DetectedType(models.TextChoices):
        NUMERIC = 'numeric', 'Numeric'
        TEXT = 'text', 'Text'
        DATE = 'date', 'Date'
        BOOLEAN = 'boolean', 'Boolean'

    dataset = models.ForeignKey(
        Dataset,
        on_delete=models.CASCADE,
        related_name='columns',
    )
    name = models.CharField(max_length=200)
    detected_type = models.CharField(
        max_length=20,
        choices=DetectedType.choices,
        default=DetectedType.TEXT,
    )
    missing_count = models.PositiveIntegerField(default=0)
    unique_count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['dataset', 'name'],
                name='unique_dataset_column_name',
            ),
        ]

    def __str__(self):
        return f'{self.dataset.name} - {self.name}'


class ValidationRule(models.Model):
    class RuleType(models.TextChoices):
        REQUIRED = 'required', 'Required'
        UNIQUE = 'unique', 'Unique'
        EMAIL_FORMAT = 'email_format', 'Email Format'
        NUMERIC_RANGE = 'numeric_range', 'Numeric Range'
        DATE_FORMAT = 'date_format', 'Date Format'
        ALLOWED_VALUES = 'allowed_values', 'Allowed Values'

    dataset = models.ForeignKey(
        Dataset,
        on_delete=models.CASCADE,
        related_name='rules',
    )
    column_name = models.CharField(max_length=200)
    rule_type = models.CharField(
        max_length=30,
        choices=RuleType.choices,
    )
    parameters = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f'{self.dataset.name}: {self.column_name} ({self.get_rule_type_display()})'


class ValidationRun(models.Model):
    class Status(models.TextChoices):
        RUNNING = 'running', 'Running'
        COMPLETED = 'completed', 'Completed'
        FAILED = 'failed', 'Failed'

    dataset = models.ForeignKey(
        Dataset,
        on_delete=models.CASCADE,
        related_name='runs',
    )
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.RUNNING,
    )
    summary = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return f'Run #{self.pk} - {self.dataset.name} ({self.status})'


class ValidationIssue(models.Model):
    run = models.ForeignKey(
        ValidationRun,
        on_delete=models.CASCADE,
        related_name='issues',
    )
    rule = models.ForeignKey(
        ValidationRule,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='issues',
    )
    row_number = models.PositiveIntegerField()
    column_name = models.CharField(max_length=200)
    original_value = models.TextField(blank=True)
    message = models.CharField(max_length=255)
    status = models.CharField(
        max_length=20,
        choices=IssueStatus.choices,
        default=IssueStatus.PENDING,
    )

    class Meta:
        indexes = [
            models.Index(fields=['run', 'status']),
        ]

    def __str__(self):
        return f'Row {self.row_number} [{self.column_name}] - {self.status}'


class IssueReview(models.Model):
    issue = models.ForeignKey(
        ValidationIssue,
        on_delete=models.CASCADE,
        related_name='reviews',
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='issue_reviews',
    )
    action = models.CharField(
        max_length=20,
        choices=IssueStatus.choices,
    )
    notes = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'Review on Issue #{self.issue_id}: {self.action}'
