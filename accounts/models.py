from django.contrib.auth.models import AbstractUser
from django.conf import settings
from django.db import models


class CustomUser(AbstractUser):
    ROLE_CHOICES = [
        ('admin', 'Admin'),
        ('finance_manager', 'Finance Manager'),
        ('project_manager', 'Project Manager'),
        ('auditor', 'Auditor'),
        ('donor', 'Donor'),
    ]
    
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='donor')
    phone = models.CharField(max_length=20, blank=True)
    organization = models.CharField(max_length=200, blank=True)
    profile_picture = models.ImageField(upload_to='profiles/', blank=True, null=True)
    is_verified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"
    
    @property
    def is_admin(self):
        return self.role == 'admin' or self.is_superuser
    
    @property
    def is_finance_manager(self):
        return self.role == 'finance_manager'
    
    @property
    def is_project_manager(self):
        return self.role == 'project_manager'
    
    @property
    def is_auditor(self):
        return self.role == 'auditor'
    
    @property
    def is_donor_role(self):
        return self.role == 'donor'
    
    def can_approve_allocations(self):
        return self.role in ['admin', 'finance_manager']
    
    def can_manage_projects(self):
        return self.role in ['admin', 'finance_manager', 'project_manager']
    
    def can_view_all(self):
        return self.role in ['admin', 'finance_manager', 'auditor']


class NGORegistration(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='ngo_registration',
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(blank=True, null=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='reviewed_ngo_registrations',
    )

    def __str__(self):
        return f'{self.user.organization} — {self.get_status_display()}'
