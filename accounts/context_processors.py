from django.conf import settings


def organization(request):
    return {'NGO_NAME': settings.NGO_NAME}
