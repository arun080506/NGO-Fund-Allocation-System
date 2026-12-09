from django.shortcuts import render, redirect
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from .forms import (
    DonorRegistrationForm,
    NGORegistrationForm,
    NGOStaffRegistrationForm,
    CustomLoginForm,
    ProfileUpdateForm,
)
from .models import CustomUser, NGORegistration


def donor_login(request):
    """Donor login page"""
    if request.user.is_authenticated:
        return redirect('donor_dashboard')
    
    if request.method == 'POST':
        form = CustomLoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            if user.role == 'donor' or user.is_superuser:
                login(request, user)
                return redirect('donor_dashboard')
            else:
                messages.error(request, 'This login is for donors only. Please use the NGO staff login.')
        else:
            messages.error(request, 'Invalid username or password.')
    else:
        form = CustomLoginForm()
    
    return render(request, 'accounts/donor_login.html', {'form': form})


def ngo_login(request):
    """NGO Staff login page"""
    if request.user.is_authenticated:
        if request.user.role != 'donor':
            return redirect('ngo_dashboard')
    
    if request.method == 'POST':
        form = CustomLoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            if user.role != 'donor' or user.is_superuser:
                login(request, user)
                return redirect('ngo_dashboard')
            else:
                messages.error(request, 'This login is for NGO staff only. Please use the Donor login.')
        else:
            messages.error(request, 'Invalid username or password.')
    else:
        form = CustomLoginForm()
    
    return render(request, 'accounts/ngo_login.html', {'form': form})


def ngo_register(request):
    """Submit an NGO account application for administrator review."""
    if request.method == 'POST':
        form = NGORegistrationForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                user = form.save()
                NGORegistration.objects.create(user=user)
            messages.success(
                request,
                'Your NGO application has been submitted. You can sign in after an administrator approves it.',
            )
            return redirect('ngo_registration_submitted')
    else:
        form = NGORegistrationForm()

    return render(request, 'accounts/ngo_register.html', {'form': form})


def ngo_registration_submitted(request):
    return render(request, 'accounts/ngo_registration_submitted.html')


def donor_register(request):
    """Donor registration"""
    if request.method == 'POST':
        form = DonorRegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(request, f'Welcome {user.first_name}! Your donor account has been created.')
            return redirect('donor_dashboard')
    else:
        form = DonorRegistrationForm()
    
    return render(request, 'accounts/donor_register.html', {'form': form})


@login_required
def ngo_staff_register(request):
    """Allow administrators to create NGO staff accounts."""
    if not request.user.is_admin:
        raise PermissionDenied

    if request.method == 'POST':
        form = NGOStaffRegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            messages.success(request, f'NGO staff account for {user.username} was created.')
            return redirect('ngo_staff_register')
    else:
        form = NGOStaffRegistrationForm()

    return render(request, 'accounts/ngo_staff_register.html', {'form': form})


def logout_view(request):
    logout(request)
    return redirect('home')


@login_required
def profile_view(request):
    if request.method == 'POST':
        form = ProfileUpdateForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, 'Profile updated successfully!')
            return redirect('profile')
    else:
        form = ProfileUpdateForm(instance=request.user)
    
    return render(request, 'accounts/profile.html', {'form': form})
