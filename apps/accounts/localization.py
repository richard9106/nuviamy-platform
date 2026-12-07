"""An explicit interface preference; never infer country, currency or consent."""
from django.conf import settings
from django.middleware.locale import LocaleMiddleware
from django.utils import translation
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_POST
from django.views.i18n import set_language


@require_POST
def set_interface_language(request):
    # Keep preference navigation distinct from clinical workflow "next" fields.
    data = request.POST.copy()
    if data.get('language') not in dict(settings.LANGUAGES):
        data.pop('language', None)
    if 'return_to' in data:
        data['next'] = data['return_to']
    request.POST = data
    return set_language(request)


class InterfaceLocaleMiddleware(LocaleMiddleware):
    def process_request(self, request):
        # English is the product default even on a Spanish-language browser.
        language = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
        if language not in dict(settings.LANGUAGES):
            language = settings.LANGUAGE_CODE
        translation.activate(language)
        request.LANGUAGE_CODE = translation.get_language()

    def process_response(self, request, response):
        response = super().process_response(request, response)
        patch_vary_headers(response, ['Cookie'])
        return response
