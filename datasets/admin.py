from django.contrib import admin

from .models import (
    Dataset,
    DatasetColumn,
    IssueReview,
    ValidationIssue,
    ValidationRule,
    ValidationRun,
)


@admin.register(Dataset)
class DatasetAdmin(admin.ModelAdmin):
    list_display = ('name', 'owner', 'row_count', 'column_count', 'uploaded_at')
    list_select_related = ('owner',)
    list_filter = ('uploaded_at',)
    search_fields = ('name', 'owner__username')


@admin.register(DatasetColumn)
class DatasetColumnAdmin(admin.ModelAdmin):
    list_display = ('name', 'dataset', 'detected_type', 'missing_count', 'unique_count')
    list_select_related = ('dataset',)
    list_filter = ('detected_type',)
    search_fields = ('name', 'dataset__name')


@admin.register(ValidationRule)
class ValidationRuleAdmin(admin.ModelAdmin):
    list_display = ('dataset', 'column_name', 'rule_type', 'is_active')
    list_select_related = ('dataset',)
    list_filter = ('rule_type', 'is_active')
    search_fields = ('column_name', 'dataset__name')


@admin.register(ValidationRun)
class ValidationRunAdmin(admin.ModelAdmin):
    list_display = ('id', 'dataset', 'status', 'started_at', 'completed_at')
    list_select_related = ('dataset',)
    list_filter = ('status', 'started_at')
    search_fields = ('dataset__name',)


@admin.register(ValidationIssue)
class ValidationIssueAdmin(admin.ModelAdmin):
    list_display = ('id', 'run', 'rule', 'row_number', 'column_name', 'status')
    list_select_related = ('run', 'run__dataset', 'rule', 'rule__dataset')
    list_filter = ('status', 'column_name')
    search_fields = ('column_name', 'message', 'original_value')


@admin.register(IssueReview)
class IssueReviewAdmin(admin.ModelAdmin):
    list_display = ('id', 'issue', 'reviewer', 'action', 'reviewed_at')
    list_select_related = ('issue', 'reviewer')
    list_filter = ('action', 'reviewed_at')
    search_fields = ('notes', 'reviewer__username')
