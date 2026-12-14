import re
from django.contrib.auth.models import User
from django.db import transaction
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema

from .exceptions import ConflictException, ValidationException
from .models import UserProfile

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def build_token_response(user: User) -> dict:
    """Генерує пару accessToken + refreshToken із роллю користувача."""
    profile, _ = UserProfile.objects.get_or_create(user=user)
    refresh = RefreshToken.for_user(user)
    refresh["email"] = user.email
    refresh["role"] = profile.role

    return {
        "accessToken": str(refresh.access_token),
        "refreshToken": str(refresh),
        "expiresIn": 900,
    }


register_schema = openapi.Schema(
    type=openapi.TYPE_OBJECT,
    required=["email", "password"],
    properties={
        "email": openapi.Schema(type=openapi.TYPE_STRING, example="student@example.com"),
        "password": openapi.Schema(type=openapi.TYPE_STRING, example="StrongPass123!"),
        "firstName": openapi.Schema(type=openapi.TYPE_STRING, example="Ілля"),
        "lastName": openapi.Schema(type=openapi.TYPE_STRING, example="Черкасов"),
    },
)

login_schema = openapi.Schema(
    type=openapi.TYPE_OBJECT,
    required=["email", "password"],
    properties={
        "email": openapi.Schema(type=openapi.TYPE_STRING, example="student@example.com"),
        "password": openapi.Schema(type=openapi.TYPE_STRING, example="StrongPass123!"),
    },
)

refresh_schema = openapi.Schema(
    type=openapi.TYPE_OBJECT,
    required=["refreshToken"],
    properties={
        "refreshToken": openapi.Schema(type=openapi.TYPE_STRING),
    },
)


@swagger_auto_schema(
    method="post",
    operation_summary="Реєстрація нового користувача",
    request_body=register_schema,
    responses={201: "Користувача створено та видано токени", 409: "Email вже зайнятий", 422: "Помилка валідації"},
)
@api_view(["POST"])
def register_user(request):
    data = request.data if isinstance(request.data, dict) else {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    first_name = str(data.get("firstName", data.get("first_name", ""))).strip()[:100]
    last_name = str(data.get("lastName", data.get("last_name", ""))).strip()[:100]

    if not email or not EMAIL_REGEX.match(email):
        raise ValidationException("Вкажіть коректну адресу електронної пошти.")

    if len(password) < 8:
        raise ValidationException("Пароль повинен містити щонайменше 8 символів.")

    if User.objects.filter(email__iexact=email).exists() or User.objects.filter(username__iexact=email).exists():
        raise ConflictException("Користувач із таким email вже зареєстрований.")

    with transaction.atomic():
        user = User.objects.create_user(
            username=email,
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
        )
        UserProfile.objects.create(user=user, role="attendee")

    return Response(build_token_response(user), status=status.HTTP_201_CREATED)


@swagger_auto_schema(
    method="post",
    operation_summary="Вхід за email та паролем (отримання JWT)",
    request_body=login_schema,
    responses={200: "Успішний вхід", 401: "Невірний email або пароль"},
)
@api_view(["POST"])
def login_user(request):
    data = request.data if isinstance(request.data, dict) else {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))

    user = User.objects.filter(email__iexact=email).first()
    if user is None or not user.check_password(password) or not user.is_active:
        return Response(
            {
                "type": "about:blank",
                "title": "Unauthorized",
                "status": 401,
                "detail": "Невірний email або пароль.",
            },
            status=status.HTTP_401_UNAUTHORIZED,
        )

    return Response(build_token_response(user), status=status.HTTP_200_OK)


@swagger_auto_schema(
    method="post",
    operation_summary="Оновлення JWT за refresh-токеном (ротація)",
    request_body=refresh_schema,
    responses={200: "Нова пара токенів", 401: "Недійсний або відкликаний refresh-токен"},
)
@api_view(["POST"])
def refresh_token_view(request):
    data = request.data if isinstance(request.data, dict) else {}
    raw_token = data.get("refreshToken") or data.get("refresh")
    if not raw_token:
        return Response(
            {"title": "Unauthorized", "status": 401, "detail": "Не передано refreshToken."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    try:
        old_refresh = RefreshToken(raw_token)
        user_id = old_refresh.get("user_id")
        user = User.objects.get(id=user_id, is_active=True)
        old_refresh.blacklist()
    except (TokenError, User.DoesNotExist):
        return Response(
            {"title": "Unauthorized", "status": 401, "detail": "Refresh-токен недійсний або вже використаний."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    return Response(build_token_response(user), status=status.HTTP_200_OK)


@swagger_auto_schema(
    method="get",
    operation_summary="Поточний автентифікований користувач",
    responses={200: "Профіль користувача", 401: "Потрібен дійсний Bearer JWT"},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_me(request):
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    return Response(
        {
            "id": request.user.id,
            "email": request.user.email,
            "firstName": request.user.first_name,
            "lastName": request.user.last_name,
            "role": profile.role,
        },
        status=status.HTTP_200_OK,
    )


@swagger_auto_schema(
    method="post",
    operation_summary="Вихід із сеансу (відкликання refresh-токена)",
    request_body=refresh_schema,
    responses={204: "Успішний вихід", 401: "Недійсний токен"},
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def logout_user(request):
    data = request.data if isinstance(request.data, dict) else {}
    raw_token = data.get("refreshToken") or data.get("refresh")
    if raw_token:
        try:
            token = RefreshToken(raw_token)
            token.blacklist()
        except TokenError:
            pass
    return Response(status=status.HTTP_204_NO_CONTENT)