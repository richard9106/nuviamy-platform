from django.urls import path
from .views import WorkspaceView, ReviewView, AddonView, ClientQuestionView

app_name = "practice_ai"
urlpatterns = [
    path("client-questions/", ClientQuestionView.as_view(), name="consult"),
    path("", WorkspaceView.as_view(), name="workspace"),
    path("review/<uuid:pk>/", ReviewView.as_view(), name="review"),
    path("subscription/<str:action>/", AddonView.as_view(), name="addon"),
]
