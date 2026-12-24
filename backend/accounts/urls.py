from django.urls import path

from . import views

urlpatterns = [
    path("register/", views.RegisterView.as_view()),
    path("login/", views.LoginView.as_view()),
    path("refresh/", views.RefreshView.as_view()),
    path("logout/", views.LogoutView.as_view()),
    path("me/", views.ProfileView.as_view()),
    path("password/", views.PasswordView.as_view()),
    path("logout-others/", views.LogoutOthersView.as_view()),
    path("email/send-code/", views.SendEmailCodeView.as_view()),
    path("email/verify/", views.VerifyEmailView.as_view()),
    path("password/forgot/", views.ForgotPasswordView.as_view()),
    path("password/reset/", views.ResetPasswordView.as_view()),
    path("recovery/dispute/", views.DisputeRecoveryView.as_view()),
    path("sessions/", views.SessionListView.as_view()),
    path("sessions/<uuid:ref>/end/", views.EndSessionView.as_view()),
]
