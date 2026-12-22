from django.http import JsonResponse


class LengthRequiredMiddleware:
    """A body sent chunked has no length, and a WSGI server hands the application none of it: it would be read as
    empty and answered as a mistake in the request. Say what is wrong instead. (The app's own requests have a length;
    the proxy limits sizes too, and `dastkar/parsers.py` limits what is read.)"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.META.get("CONTENT_LENGTH") and "chunked" in request.META.get("HTTP_TRANSFER_ENCODING", "").lower():
            error = {"code": "length_required", "message": "The request must say how long it is."}
            return JsonResponse({"error": error}, status=411)
        return self.get_response(request)
