from rest_framework.response import Response
from rest_framework.views import APIView

from core.mongo import serialize
from core.throttling import AIRateThrottle, UserRateThrottle


class API(APIView):
    """Base des vues authentifiées."""

    @property
    def owner_id(self):
        return self.request.user.oid

    def ok(self, data, status: int = 200):
        return Response(serialize(data), status=status)


class AIView(API):
    """Vues qui appellent un LLM : limitation de débit plus stricte."""

    def get_throttles(self):
        if self.request.method == "POST":
            return [UserRateThrottle(), AIRateThrottle()]
        return [UserRateThrottle()]
