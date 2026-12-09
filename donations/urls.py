from django.urls import path
from . import views

urlpatterns = [
    # Public
    path('', views.home, name='home'),
    path('api/balance/', views.api_balance, name='api_balance'),
    path('api/projects/', views.api_projects, name='api_projects'),
    path('api/payments/razorpay/order/', views.create_razorpay_order, name='create_razorpay_order'),
    path('api/payments/razorpay/verify/', views.verify_razorpay_payment, name='verify_razorpay_payment'),
    path('api/payments/razorpay/webhook/', views.razorpay_webhook, name='razorpay_webhook'),
    
    # Dashboards
    path('dashboard/', views.ngo_dashboard, name='ngo_dashboard'),
    path('donor/dashboard/', views.donor_dashboard, name='donor_dashboard'),
    
    # Donor Portal
    path('donor/donate/', views.make_donation, name='make_donation'),
    path('donor/donations/', views.my_donations, name='my_donations'),
    path('donor/donation/<int:pk>/', views.donor_donation_detail, name='donor_donation_detail'),
    
    # Donations Management (NGO)
    path('donations/', views.donation_list, name='donation_list'),
    path('donations/add/', views.add_donation, name='add_donation'),
    
    # Projects
    path('projects/', views.project_list, name='project_list'),
    path('projects/add/', views.add_project, name='add_project'),
    path('projects/<int:pk>/', views.project_detail, name='project_detail'),
    path('projects/<int:pk>/edit/', views.edit_project, name='edit_project'),
    
    # Fund Allocations
    path('allocations/', views.allocation_list, name='allocation_list'),
    path('allocations/add/', views.add_allocation, name='add_allocation'),
    path('allocations/<int:pk>/approve/', views.approve_allocation, name='approve_allocation'),
    
    # Expenses
    path('expenses/', views.expense_list, name='expense_list'),
    path('expenses/add/', views.add_expense, name='add_expense'),
    path('expenses/<int:pk>/approve/', views.approve_expense, name='approve_expense'),
    
    # Audit
    path('audit/', views.audit_log, name='audit_log'),
]
