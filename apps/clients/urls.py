from django.urls import path

from .views import ClientCreateView, ClientDeleteView, ClientDetailView, ClientListView, ClientUpdateView
from .workspace import AdministrativeNoteCreateView, ClientFormsShareView
from apps.portal.profile_views import ProfileSubmissionReviewView

from .imports import ContactImportView

app_name = 'clients'

urlpatterns = [
    path('import/', ContactImportView.as_view(), name='import'),
    path('', ClientListView.as_view(), name='list'),
    path('<int:pk>/', ClientDetailView.as_view(), name='detail'),
    path('new/', ClientCreateView.as_view(), name='create'),
    path('<int:pk>/edit/', ClientUpdateView.as_view(), name='edit'),
    path('<int:pk>/delete/', ClientDeleteView.as_view(), name='delete'),
    path('<int:pk>/administrative-notes/new/', AdministrativeNoteCreateView.as_view(), name='administrative_note'),
    path('<int:pk>/share-forms/', ClientFormsShareView.as_view(), name='share_forms'),
    path('<int:pk>/information/<int:submission_id>/', ProfileSubmissionReviewView.as_view(), name='profile_submission'),
]
