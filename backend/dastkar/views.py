import logging

from django.db import Error, connection
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

logger = logging.getLogger(__name__)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Error:
        # Details go to the server log only; they can include host and user names.
        logger.exception("Health check could not query the database")
        return Response({"status": "error", "database": "unavailable"}, status=503)
    return Response({"status": "ok", "database": connection.vendor})
