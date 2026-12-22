"""Django sessions and shared sign-in limits for the application and admin."""

import logging
import math
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import login, logout
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.forms import AuthenticationForm
from django.db import transaction
from django.db.models import F
from django.http import JsonResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .db import retry_reservation
from .models import LoginBudget

log = logging.getLogger(__name__)


@retry_reservation
@transaction.atomic
def reserve_attempt(address, username):
    now = timezone.now()
    expiry = now + timedelta(seconds=settings.LOGIN_WINDOW_SECONDS)
    LoginBudget.objects.filter(expires__lte=now).delete()
    reserved = []
    for kind, value in [("ip", address), ("account", username.casefold())]:
        key = salted_hmac(kind, value, algorithm="sha256").hexdigest()
        budget, _ = LoginBudget.objects.select_for_update().get_or_create(
            key=key, defaults={"expires": expiry}
        )
        if budget.attempts >= settings.LOGIN_ATTEMPTS:
            return [], max(1, math.ceil((budget.expires - now).total_seconds()))
        budget.attempts += 1
        budget.save(update_fields=["attempts"])
        reserved.append(budget)
    return reserved, 0


class AccountBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        if request is None or not username or not password:
            return None
        budgets, retry = reserve_attempt(request.META.get("REMOTE_ADDR", "unknown"), username)
        if retry:
            request.retry_after = retry
            return None
        user = super().authenticate(request, username, password, **kwargs)
        if user is None:
            log.warning("Account sign-in rejected")
        else:
            for budget in budgets:
                LoginBudget.objects.filter(
                    pk=budget.pk, expires=budget.expires, attempts__gt=0
                ).update(attempts=F("attempts") - 1)
        return user


@never_cache
@ensure_csrf_cookie
@sensitive_post_parameters("password")
@require_http_methods(["GET", "POST", "DELETE"])
def session_view(request):
    if request.method == "DELETE":
        logout(request)
    elif request.method == "POST":
        form = AuthenticationForm(request, data=request.POST)
        if not form.is_valid():
            if retry := getattr(request, "retry_after", None):
                return JsonResponse(
                    {"detail": f"Too many attempts. Retry in {retry} seconds."},
                    status=429,
                    headers={"Retry-After": str(retry)},
                )
            return JsonResponse({"detail": "Invalid username or password."}, status=401)
        login(request, form.get_user())
    username = request.user.get_username() if request.user.is_authenticated else None
    return JsonResponse({"username": username})
