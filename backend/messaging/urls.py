from django.urls import path

from . import views as v

urlpatterns = [
    path("summary/", v.SummaryView.as_view()),
    path("conversations/", v.ConversationsView.as_view()),
    path("conversations/lookup/", v.LookupView.as_view()),
    path("conversations/<str:ref>/", v.ConversationView.as_view()),
    path("conversations/<str:ref>/messages/", v.MessagesView.as_view()),
    path("conversations/<str:ref>/read/", v.ReadView.as_view()),
    path("conversations/<str:ref>/close/", v.CloseView.as_view()),
    path("conversations/<str:ref>/reopen/", v.ReopenView.as_view()),
    path("submissions/<str:key>/", v.SubmissionView.as_view()),
]
