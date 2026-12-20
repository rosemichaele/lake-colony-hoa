from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path
from django.views.generic import RedirectView

from community import views
from community.throttle import LoginForm

urlpatterns = [
    path("", views.home, name="home"),
    path("healthz/", views.healthz, name="healthz"),
    path("calendar/", views.community_calendar, name="calendar"),
    path("photos/", views.photos, name="photos"),
    path("privacy-and-guidelines/", views.site_policies, name="site_policies"),
    path("index.html", RedirectView.as_view(pattern_name="home", permanent=True)),
    path("calendar-of-events.html", RedirectView.as_view(pattern_name="calendar", permanent=True)),
    path("photos.html", RedirectView.as_view(pattern_name="photos", permanent=True)),
    path("hoa-documents.html", RedirectView.as_view(pattern_name="documents", permanent=True)),
    path("apps/member/login", RedirectView.as_view(pattern_name="login")),
    path("login/", auth_views.LoginView.as_view(authentication_form=LoginForm), name="login"),
    path("signup/", views.signup, name="signup"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path(
        "account/password/",
        auth_views.PasswordChangeView.as_view(template_name="community/password_change_form.html"),
        name="password_change",
    ),
    path(
        "account/password/done/",
        auth_views.PasswordChangeDoneView.as_view(template_name="community/password_change_done.html"),
        name="password_change_done",
    ),
    path("residents/", views.resident_home, name="resident_home"),
    path("residents/documents/", views.documents, name="documents"),
    path("residents/documents/<int:pk>/download/", views.download_document, name="download_document"),
    path("residents/discussions/", views.topics, name="topics"),
    path("residents/discussions/new/", views.new_topic, name="new_topic"),
    path("residents/discussions/<int:pk>/", views.topic_detail, name="topic_detail"),
    path("residents/discussions/<int:pk>/edit/", views.edit_topic, name="edit_topic"),
    path("residents/discussions/<int:pk>/delete/", views.delete_topic, name="delete_topic"),
    path("residents/discussions/replies/<int:pk>/edit/", views.edit_reply, name="edit_reply"),
    path("residents/discussions/replies/<int:pk>/delete/", views.delete_reply, name="delete_reply"),
    path("staff-document/<str:name>/", views.admin_document_file, name="admin_document_file"),
    path("admin/", admin.site.urls),
]
