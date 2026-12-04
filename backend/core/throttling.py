from rest_framework import throttling


class UserRateThrottle(throttling.SimpleRateThrottle):
    scope = "user"

    def get_cache_key(self, request, view):
        if request.user is None:
            return None
        return f"throttle_{self.scope}_{request.user.id}"


class AnonRateThrottle(throttling.SimpleRateThrottle):
    scope = "anon"

    def get_cache_key(self, request, view):
        if request.user is not None:
            return None
        return f"throttle_{self.scope}_{self.get_ident(request)}"


class AuthRateThrottle(throttling.SimpleRateThrottle):
    scope = "auth"

    def get_cache_key(self, request, view):
        return f"throttle_{self.scope}_{self.get_ident(request)}"


class AIRateThrottle(UserRateThrottle):
    scope = "ai"


class IntegrationRateThrottle(throttling.SimpleRateThrottle):
    scope = "integration"

    def get_cache_key(self, request, view):
        key_id = getattr(request.auth, "key_id", None)
        owner = getattr(request.auth, "owner_id", None)
        return f"throttle_{self.scope}_{owner}_{key_id}" if key_id else None
