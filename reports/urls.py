from django.urls import path
from . import views

urlpatterns = [
    path('', views.reports_home, name='reports_home'),
    path('donations/', views.donation_report, name='donation_report'),
    path('projects/', views.project_report, name='project_report'),
    path('summary/', views.financial_summary, name='financial_summary'),
    path('export/<str:report_type>/', views.export_csv, name='export_csv'),
]
