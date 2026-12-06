import calendar
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .forms import ReplyForm, TopicForm
from .models import Document, Event, HomePage, Topic


def home(request):
    return render(
        request,
        "community/home.html",
        {
            "homepage": HomePage.objects.first(),
            "events": Event.objects.filter(is_published=True, date__gte=timezone.localdate())[:3],
        },
    )


def community_calendar(request):
    today = timezone.localdate()
    month = today.replace(day=1)
    if "month" in request.GET:
        try:
            month = date.fromisoformat(request.GET["month"] + "-01")
            if not 2 <= month.year <= 9998:
                raise ValueError
        except ValueError as exc:
            raise Http404("Invalid calendar month.") from exc

    last_day = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    events = list(Event.objects.filter(is_published=True, date__range=(month, last_day)))
    events_by_date = defaultdict(list)
    for event in events:
        events_by_date[event.date].append(event)

    weeks = calendar.Calendar(firstweekday=calendar.SUNDAY).monthdatescalendar(month.year, month.month)
    return render(
        request,
        "community/calendar.html",
        {
            "month": month,
            "today": today,
            "previous_month": (month - timedelta(days=1)) if month != date(2, 1, 1) else None,
            "next_month": (last_day + timedelta(days=1)) if month != date(9998, 12, 1) else None,
            "weeks": [
                [(day, events_by_date.get(day, ())) for day in week]
                for week in weeks
            ],
            "events": events,
        },
    )


@never_cache
@login_required
def resident_home(request):
    return render(request, "community/residents.html")


@never_cache
@login_required
def documents(request):
    published = Document.objects.filter(is_published=True)
    page = Paginator(published, 25).get_page(request.GET.get("page"))
    return render(request, "community/documents.html", {"page_obj": page})


def document_response(document):
    try:
        file = document.file.open("rb")
    except FileNotFoundError as exc:
        raise Http404("This document is unavailable.") from exc

    suffix = Path(document.file.name).suffix
    title = " ".join(document.title.splitlines())
    return FileResponse(
        file,
        as_attachment=True,
        filename=f"{title}{suffix}",
        content_type="application/octet-stream",
    )


@never_cache
@login_required
@require_safe
def download_document(request, pk):
    return document_response(get_object_or_404(Document, pk=pk, is_published=True))


@never_cache
@permission_required("community.view_document", raise_exception=True)
@require_safe
def admin_document_file(request, name):
    return document_response(get_object_or_404(Document, file=name))


@never_cache
@login_required
def topics(request):
    visible = (
        Topic.objects.filter(is_hidden=False)
        .select_related("author")
        .annotate(reply_count=Count("replies", filter=Q(replies__is_hidden=False)))
        .order_by("-created_at", "-pk")
    )
    page = Paginator(visible, 20).get_page(request.GET.get("page"))
    return render(request, "community/topics.html", {"page_obj": page})


@never_cache
@login_required
def new_topic(request):
    form = TopicForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        topic = form.save(commit=False)
        topic.author = request.user
        topic.save()
        return redirect("topic_detail", pk=topic.pk)
    return render(request, "community/new_topic.html", {"form": form})


@never_cache
@login_required
def topic_detail(request, pk):
    visible = Topic.objects.filter(is_hidden=False).select_related("author")
    topic = get_object_or_404(visible, pk=pk)
    form = ReplyForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if topic.is_locked:
            return redirect("topic_detail", pk=topic.pk)
        if form.is_valid():
            with transaction.atomic():
                topic = get_object_or_404(Topic.objects.select_for_update(), pk=pk, is_hidden=False)
                if not topic.is_locked:
                    reply = form.save(commit=False)
                    reply.topic = topic
                    reply.author = request.user
                    reply.save()
                    last_page = Paginator(topic.replies.filter(is_hidden=False), 25).num_pages
                    url = reverse("topic_detail", args=[topic.pk])
                    return redirect(f"{url}?page={last_page}#reply-{reply.pk}")
            return redirect("topic_detail", pk=topic.pk)

    replies = topic.replies.filter(is_hidden=False).select_related("author")
    page = Paginator(replies, 25).get_page(request.GET.get("page"))
    return render(request, "community/topic.html", {"topic": topic, "form": form, "page_obj": page})
