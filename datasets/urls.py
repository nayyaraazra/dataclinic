from django.urls import path

from . import views

app_name = 'datasets'

urlpatterns = [
    path('', views.dataset_list, name='list'),
    path('upload/', views.dataset_upload, name='upload'),
    path('<int:pk>/preview/', views.dataset_preview, name='preview'),
    path('<int:pk>/delete/', views.dataset_delete, name='delete'),
    path('<int:pk>/profile/', views.dataset_profile, name='profile'),
    path('<int:pk>/rules/', views.dataset_rules, name='rules'),
    path('<int:pk>/validation/', views.dataset_validation_history, name='validation'),
    path('runs/<int:run_id>/', views.validation_run_detail, name='run_detail'),
    path('<int:pk>/clean/', views.dataset_clean, name='clean'),
    path('<int:pk>/report/', views.dataset_report, name='report'),
    path('<int:pk>/export/', views.dataset_export, name='export'),
]
