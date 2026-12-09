from django.contrib import admin
from .models import (Donor, Donation, Project, FundAllocation, Expense, 
                     AuditLog, AvailableBalance, Receipt, PaymentTransaction, AllocationApproval)


@admin.register(Donor)
class DonorAdmin(admin.ModelAdmin):
    list_display = ['name', 'email', 'phone', 'total_donated', 'created_at']
    search_fields = ['name', 'email']


@admin.register(Donation)
class DonationAdmin(admin.ModelAdmin):
    list_display = ['transaction_id', 'donor', 'amount', 'category', 'payment_status', 'payment_date']
    list_filter = ['payment_status', 'category', 'payment_method']
    search_fields = ['transaction_id', 'donor__name']
    readonly_fields = ['transaction_id', 'hash_chain']


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ['name', 'status', 'estimated_budget', 'allocated_budget', 'spent_amount', 'utilization_percentage']
    list_filter = ['status']
    search_fields = ['name']


@admin.register(FundAllocation)
class FundAllocationAdmin(admin.ModelAdmin):
    list_display = ['project', 'amount', 'status', 'requested_by', 'approved_by', 'allocation_date']
    list_filter = ['status']


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ['title', 'project', 'amount', 'category', 'status', 'expense_date']
    list_filter = ['status', 'category']


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ['action_type', 'user', 'model_name', 'timestamp', 'ip_address']
    list_filter = ['action_type']
    readonly_fields = ['user', 'action_type', 'timestamp', 'ip_address', 'previous_value', 'new_value']


admin.site.register(AvailableBalance)
admin.site.register(Receipt)
admin.site.register(PaymentTransaction)
admin.site.register(AllocationApproval)
