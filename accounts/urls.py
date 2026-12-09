from django.urls import path
from . import views

urlpatterns = [
    path('login/donor/', views.donor_login, name='donor_login'),
    path('login/ngo/', views.ngo_login, name='ngo_login'),
    path('login/', views.ngo_login, name='login'),
    path('register/ngo/', views.ngo_register, name='ngo_register'),
    path('register/ngo/submitted/', views.ngo_registration_submitted, name='ngo_registration_submitted'),
    path('register/donor/', views.donor_register, name='donor_register'),
    path('register/ngo/staff/', views.ngo_staff_register, name='ngo_staff_register'),
    path('logout/', views.logout_view, name='logout'),
    path('profile/', views.profile_view, name='profile'),
]
