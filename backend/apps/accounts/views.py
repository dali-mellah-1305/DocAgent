from pydantic import Field
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import service
from core.api import API
from core.auth import create_access_token
from core.throttling import AuthRateThrottle
from core.validation import Body, parse_body


class Register(Body):
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=12, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)


class Login(Body):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


def _public(user: dict) -> dict:
    return {"id": str(user["_id"]), "email": user["email"], "display_name": user["display_name"],
            "role": user["role"], "preferences": user["preferences"]}


def _session(user: dict, status: int = 200) -> Response:
    token, ttl = create_access_token(str(user["_id"]))
    return Response({"user": _public(user), "access_token": token, "expires_in": ttl}, status=status)


class RegisterView(APIView):
    authentication_classes: list = []
    permission_classes: list = []
    throttle_classes = [AuthRateThrottle]

    def post(self, request):
        body = parse_body(Register, request.data)
        return _session(service.create_user(body.email, body.password, body.display_name), 201)


class LoginView(APIView):
    authentication_classes: list = []
    permission_classes: list = []
    throttle_classes = [AuthRateThrottle]

    def post(self, request):
        body = parse_body(Login, request.data)
        return _session(service.authenticate(body.email, body.password))


class MeView(API):
    def get(self, request):
        user = request.user
        return self.ok({"id": user.id, "email": user.email, "display_name": user.display_name, "role": user.role,
                        "preferences": user.preferences})

    def delete(self, request):
        service.delete_account(self.owner_id)
        return Response(status=204)
