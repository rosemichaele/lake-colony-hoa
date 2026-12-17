import calendar
import logging
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from django.contrib.auth import login
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db import DatabaseError, connection, transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .forms import ReplyForm, ResidentSignupForm, TopicForm
from .models import Document, Event, HomePage, Topic

logger = logging.getLogger(__name__)

HOMEPAGE_SLIDES = (
    {
        "src": "community/carousel/entrance-sign.png",
        "alt": "Lake Colony stone and wrought-iron neighborhood entrance sign with flowers",
        "caption": "Lake Colony neighborhood entrance",
    },
    {
        "src": "community/carousel/playground.png",
        "alt": "Lake Colony Recreation Club wooden playground with swings and slides",
        "caption": "Recreation Club playground",
    },
    {
        "src": "community/carousel/tennis-courts.jpg",
        "alt": "Two blue tennis courts at the Lake Colony Recreation Club surrounded by trees",
        "caption": "Recreation Club tennis courts",
    },
    {
        "src": "community/carousel/pool-entrance.jpg",
        "alt": "Walkway and stairs leading down to the Lake Colony Recreation Club swimming pool",
        "caption": "Walkway to the swimming pool",
    },
    {
        "src": "community/carousel/swimming-pool.jpg",
        "alt": "Lake Colony Recreation Club swimming pool with lounge chairs and umbrellas",
        "caption": "Recreation Club swimming pool",
    },
    {
        "src": "community/carousel/pool-gazebo.jpg",
        "alt": "Poolside wooden deck and covered gazebo with seating at Lake Colony Recreation Club",
        "caption": "Poolside deck and gazebo",
    },
)

NEIGHBORHOOD_PHOTOS = (
    {
        "src": "community/photos/fall-color.jpg",
        "alt": "Autumn foliage along a Lake Colony neighborhood street",
        "caption": "Fall color is glorious in our neighborhood.",
    },
    {
        "src": "community/photos/kitchen-window-1.jpg",
        "alt": "White-tailed deer standing on a wooded ivy-covered hillside next to a bird feeder",
        "caption": "Look what's outside my kitchen window.",
    },
    {
        "src": "community/photos/kitchen-window-2.jpg",
        "alt": "Red fox sitting beside a stone retaining wall in a backyard seen through a kitchen window",
        "caption": "Same window different month",
    },
    {
        "src": "community/photos/december-2017-snow.jpg",
        "alt": "Snow-covered Lake Colony neighborhood in December 2017",
        "caption": "Snow in December 2017",
    },
)


@require_safe
@never_cache
def healthz(request):
    """Report whether the app can serve requests, for deploys and uptime monitors.

    Returns 200 "ok" when the database can be queried, otherwise 503.
    """
    try:
        with connection.cursor() as cursor:
            # A real table, so a missing or unmigrated database file fails instead of being silently created.
            cursor.execute("SELECT 1 FROM django_migrations LIMIT 1")
    except DatabaseError:
        # Django also logs the 503 at ERROR. Neither is emailed (community/log_filters.py): the uptime monitor alerts.
        logger.warning("Health check failed: database query error", exc_info=True)
        return HttpResponse("database unavailable\n", status=503, content_type="text/plain")
    return HttpResponse("ok\n", content_type="text/plain")


def home(request):
    """Render the public homepage with the next three upcoming published events."""
    return render(
        request,
        "community/home.html",
        {
            "homepage": HomePage.objects.first(),
            "events": Event.objects.filter(is_published=True, date__gte=timezone.localdate())[:3],
            "slides": HOMEPAGE_SLIDES,
        },
    )


def photos(request):
    """Render the public neighborhood photo gallery."""
    return render(
        request,
        "community/photos.html",
        {
            "neighborhood_photos": NEIGHBORHOOD_PHOTOS,
            "amenity_photos": HOMEPAGE_SLIDES,
        },
    )


def community_calendar(request):
    """Render the public monthly event calendar for the requested or current month."""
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
            "weeks": [[(day, events_by_date.get(day, ())) for day in week] for week in weeks],
            "events": events,
        },
    )


@never_cache
def signup(request):
    """Display and process the household-code signup form, signing the new resident in on success."""
    if request.user.is_authenticated:
        return redirect("resident_home")
    form = ResidentSignupForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid() and (user := form.save()):
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return redirect("resident_home")
    return render(request, "community/signup.html", {"form": form})


@never_cache
@login_required
def resident_home(request):
    """Render the authenticated resident portal landing page."""
    return render(request, "community/residents.html")


@never_cache
@login_required
def documents(request):
    """Render a paginated list of published documents for active residents."""
    published = Document.objects.filter(is_published=True)
    page = Paginator(published, 25).get_page(request.GET.get("page"))
    return render(request, "community/documents.html", {"page_obj": page})


def document_response(document):
    """Stream a stored document as a downloadable attachment or raise Http404 if missing."""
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
    """Serve a published document to an authenticated resident."""
    return document_response(get_object_or_404(Document, pk=pk, is_published=True))


@never_cache
@permission_required("community.view_document", raise_exception=True)
@require_safe
def admin_document_file(request, name):
    """Serve any stored document file to an authorized admin user."""
    return document_response(get_object_or_404(Document, file=name))


@never_cache
@login_required
def topics(request):
    """Render a paginated list of visible resident discussion topics."""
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
    """Display and process the form for starting a new resident discussion topic."""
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
    """Display a visible discussion topic with paginated replies and handle new replies."""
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
