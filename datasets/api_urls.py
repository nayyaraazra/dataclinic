from django.urls import path

from . import api_views

urlpatterns = [
    path('datasets/', api_views.api_dataset_list, name='api_dataset_list'),
    path('datasets/<int:pk>/preview/', api_views.api_dataset_preview, name='api_dataset_preview'),
    path('datasets/<int:pk>/profile/', api_views.api_dataset_profile, name='api_dataset_profile'),
    path('datasets/<int:pk>/rules/', api_views.api_dataset_rules, name='api_dataset_rules'),
    path('rules/<int:rule_id>/toggle/', api_views.api_rule_toggle, name='api_rule_toggle'),
    path('rules/<int:rule_id>/delete/', api_views.api_rule_delete, name='api_rule_delete'),
    path('datasets/<int:pk>/validate/', api_views.api_dataset_validate, name='api_dataset_validate'),
    path('runs/<int:run_id>/issues/', api_views.api_run_issues, name='api_run_issues'),
    path('runs/<int:run_id>/issues/bulk-review/', api_views.api_run_bulk_review, name='api_run_bulk_review'),
    path('issues/<int:issue_id>/review/', api_views.api_issue_review, name='api_issue_review'),
    path('datasets/<int:pk>/clean/', api_views.api_dataset_clean, name='api_dataset_clean'),
    path('datasets/<int:pk>/report/', api_views.api_dataset_report, name='api_dataset_report'),
]
