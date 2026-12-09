from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.utils import timezone
from .models import CustomUser, NGORegistration


@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    list_display = ['username', 'email', 'first_name', 'last_name', 'role', 'is_verified', 'date_joined']
    list_filter = ['role', 'is_verified', 'is_active']
    search_fields = ['username', 'email', 'first_name', 'last_name']
    
    fieldsets = UserAdmin.fieldsets + (
        ('NGO Details', {'fields': ('role', 'phone', 'organization', 'profile_picture', 'is_verified')}),
    )
    
    add_fieldsets = UserAdmin.add_fieldsets + (
        ('NGO Details', {'fields': ('role', 'phone', 'organization', 'email')}),
    )


@admin.action(description='Approve selected NGO applications')
def approve_ngo_registrations(modeladmin, request, queryset):
    pending = queryset.filter(status='pending').select_related('user')
    for application in pending:
        application.user.is_active = True
        application.user.is_verified = True
        application.user.save(update_fields=['is_active', 'is_verified'])
        application.status = 'approved'
        application.reviewed_at = timezone.now()
        application.reviewed_by = request.user
        application.save(update_fields=['status', 'reviewed_at', 'reviewed_by'])


@admin.action(description='Reject selected NGO applications')
def reject_ngo_registrations(modeladmin, request, queryset):
    pending = queryset.filter(status='pending')
    pending.update(
        status='rejected',
        reviewed_at=timezone.now(),
        reviewed_by=request.user,
    )


@admin.register(NGORegistration)
class NGORegistrationAdmin(admin.ModelAdmin):
    list_display = ('organization', 'applicant', 'email', 'status', 'submitted_at')
    list_filter = ('status', 'submitted_at')
    search_fields = ('user__organization', 'user__username', 'user__email', 'user__first_name', 'user__last_name')
    readonly_fields = ('user', 'submitted_at', 'reviewed_at', 'reviewed_by')
    actions = (approve_ngo_registrations, reject_ngo_registrations)

    @admin.display(description='NGO name', ordering='user__organization')
    def organization(self, obj):
        return obj.user.organization

    @admin.display(description='Applicant', ordering='user__last_name')
    def applicant(self, obj):
        return obj.user.get_full_name()

    @admin.display(description='Email', ordering='user__email')
    def email(self, obj):
        return obj.user.email
