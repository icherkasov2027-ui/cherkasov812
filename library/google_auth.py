import base64
import hashlib
import secrets
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.http import HttpResponseRedirect, JsonResponse
from drf_yasg.utils import swagger_auto_schema
from rest_framework.decorators import api_view

from .auth_views import build_token_response
from .models import UserProfile


def _generate_pkce():
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


@swagger_auto_schema(
    method="get",
    operation_summary="Початок входу через Google OAuth 2.0 (редірект на Google)",
    responses={302: "Перенаправлення на Google", 503: "Google OAuth вимкнено"},
)
@api_view(["GET"])
def google_login(request):
    if not getattr(settings, "GOOGLE_ENABLED", False):
        return JsonResponse(
            {"title": "Google sign-in is disabled", "status": 503, "detail": "Set GOOGLE_ENABLED=True in .env"},
            status=503,
        )

    state = secrets.token_urlsafe(32)
    verifier, challenge = _generate_pkce()
    request.session["google_oauth_state"] = state
    request.session["google_oauth_verifier"] = verifier

    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    response = HttpResponseRedirect(f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}")
    response["Cache-Control"] = "no-store"
    return response


@swagger_auto_schema(
    method="get",
    operation_summary="Callback Google OAuth 2.0 (обмін коду на локальний JWT)",
    responses={200: "Успішний вхід через Google", 400: "Невірний або прострочений state", 409: "Email вже зайнятий"},
)
@api_view(["GET"])
def google_callback(request):
    code = request.GET.get("code")
    state = request.GET.get("state")
    saved_state = request.session.pop("google_oauth_state", None)
    verifier = request.session.pop("google_oauth_verifier", None)

    if not code or not state or state != saved_state or not verifier:
        return JsonResponse(
            {
                "title": "Google sign-in failed",
                "status": 400,
                "detail": "Invalid or expired OAuth state. Restart login via /api/auth/google/login.",
            },
            status=400,
        )

    token_resp = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": code,
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        },
        timeout=15,
    )
    if token_resp.status_code != 200:
        return JsonResponse({"title": "Google token exchange failed", "status": 400}, status=400)

    access_token = token_resp.json().get("access_token")
    userinfo_resp = requests.get(
        "https://openidconnect.googleapis.com/v1/userinfo",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=15,
    )
    if userinfo_resp.status_code != 200:
        return JsonResponse({"title": "Google userinfo failed", "status": 400}, status=400)

    info = userinfo_resp.json()
    google_id = info.get("sub")
    email = (info.get("email") or "").strip().lower()
    if not google_id or not email or not info.get("email_verified"):
        return JsonResponse({"title": "Google profile is incomplete or unverified", "status": 400}, status=400)

    profile = UserProfile.objects.select_related("user").filter(google_id=google_id).first()
    if profile:
        user = profile.user
    else:
        if User.objects.filter(email__iexact=email).exists():
            return JsonResponse(
                {
                    "title": "Conflict",
                    "status": 409,
                    "detail": "Account with this email already exists. Automatic linking is disabled.",
                },
                status=409,
            )
        with transaction.atomic():
            user = User.objects.create_user(
                username=email,
                email=email,
                password=secrets.token_urlsafe(32),
                first_name=(info.get("given_name") or "")[:100],
                last_name=(info.get("family_name") or "")[:100],
            )
            UserProfile.objects.create(user=user, role="attendee", google_id=google_id)

    resp = JsonResponse(build_token_response(user), status=200)
    resp["Cache-Control"] = "no-store"
    resp["Referrer-Policy"] = "no-referrer"
    return resp