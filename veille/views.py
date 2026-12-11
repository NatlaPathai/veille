import secrets
from datetime import datetime
from urllib.parse import urlencode
import requests
from django import forms
from django.conf import settings
from django.core import signing
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db import transaction, IntegrityError
from django.db.models import Q, Count
from django.core.paginator import Paginator
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_http_methods
from .models import Space, Source, Axis, Article, Newsletter, NewsletterItem, Recipient, Selection, Job, Installation, WebSnapshot
from .forms import SpaceForm, SettingsForm, SourceForm, AxisForm, RecipientForm, ArticleForm, AccountForm
from .boolean import matches
from . import services


def space_for(request, sid):
    return get_object_or_404(Space.objects.filter(members=request.user), pk=sid)


def context(request, space, **kwargs):
    stats = selection_stats(request.user, space)
    return {'space': space, 'all_spaces': request.user.spaces.all(), 'active_collection': space.jobs.filter(kind='collect', status__in=['queued', 'running']).first(), 'active_source_count': space.sources.filter(enabled=True).count(), 'last_collection': space.jobs.filter(kind='collect', object_id=0).first(), 'selection_count': stats['count'], 'newsletter_selection_count': stats['newsletter_count'], **kwargs}


def selection_stats(user, space):
    values = Selection.objects.filter(user=user, article__space=space, article__deleted_at=None, article__purged_at=None, article__reserved_by=None).aggregate(count=Count('pk'), newsletter_count=Count('pk', filter=Q(article__distributed_at=None)))
    return values


def action_token(request, space, purpose, **payload):
    return signing.dumps({'space': space.pk, 'user': request.user.pk, **payload}, salt=purpose, compress=True)


def read_action_token(request, space, purpose, token):
    try:
        data = signing.loads(token, salt=purpose, max_age=3600)
        if data['space'] != space.pk or data['user'] != request.user.pk: raise ValueError()
        return data
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        raise ValueError('Confirmation expirée ou invalide. Rechargez la page de confirmation.')


def article_results(space, params):
    qs = space.articles.filter(purged_at=None)
    state = params.get('state', 'available')
    if state not in ['available', 'sent', 'all', 'trash']: state = 'available'
    qs = qs.filter(deleted_at__isnull=state != 'trash')
    if state == 'available': qs = qs.filter(distributed_at=None, reserved_by=None)
    elif state == 'sent': qs = qs.filter(distributed_at__isnull=False)
    q = params.get('q', '').strip()
    if q: qs = qs.filter(Q(title__icontains=q) | Q(excerpt__icontains=q) | Q(keywords__icontains=q))
    for param, field in [('axis', 'axes__pk'), ('source', 'sources__pk')]:
        value = params.get(param, '')
        if value.isdecimal() and len(value) <= 18: qs = qs.filter(**{field: value})
    for param, field in [('from', 'published__date__gte'), ('to', 'published__date__lte')]:
        try:
            if params.get(param): qs = qs.filter(**{field: datetime.strptime(params[param], '%Y-%m-%d').date()})
        except ValueError: pass
    return qs.distinct().order_by('title' if params.get('sort') == 'title' else '-collected')


def setup(request):
    if User.objects.exists(): return redirect('login')
    form = AccountForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            Installation.objects.get_or_create(pk=1)
            gate = Installation.objects.select_for_update().get(pk=1)
            if gate.configured or User.objects.exists(): return redirect('login')
            user = form.save(commit=False)
            user.is_staff = user.is_superuser = True
            user.save()
            gate.configured = True
            gate.save()
        login(request, user)
        return redirect('spaces')
    return render(request, 'setup.html', {'form': form})


def spaces(request):
    if not User.objects.exists(): return redirect('setup')
    if not request.user.is_authenticated: return redirect('login')
    form = SpaceForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        space = form.save()
        space.members.add(request.user)
        space.next_run = services.next_collection(space)
        space.save()
        return redirect('axes', sid=space.pk)
    return render(request, 'spaces.html', {'form': form, 'spaces': request.user.spaces.annotate(article_count=Count('articles', filter=Q(articles__deleted_at=None, articles__purged_at=None), distinct=True))})


@login_required
def articles(request, sid):
    space = space_for(request, sid)
    qs = article_results(space, request.GET).prefetch_related('axes', 'sources')
    state = request.GET.get('state', 'available')
    if state not in ['available', 'sent', 'all', 'trash']: state = 'available'
    q = request.GET.get('q', '').strip()
    page = Paginator(qs, 24).get_page(request.GET.get('page'))
    selected = set(Selection.objects.filter(user=request.user, article__space=space).values_list('article_id', flat=True))
    return render(request, 'articles.html', context(request, space, page=page, selected=selected, state=state, q=q, axes=space.axes.all(), sources=space.sources.all(), selectable_count=qs.filter(deleted_at=None, reserved_by=None).count(), trash_count=space.articles.filter(deleted_at__isnull=False, purged_at=None).count()))


@login_required
def article(request, sid, pk):
    space = space_for(request, sid)
    if request.method == 'POST':
        with transaction.atomic():
            art = get_object_or_404(Article.objects.select_for_update(), space=space, pk=pk, purged_at=None)
            if art.deleted_at:
                return HttpResponse('Restaurez cet article avant de le modifier.', status=409)
            form = ArticleForm(request.POST, instance=art, space=space)
            if form.is_valid():
                form.save()
                messages.success(request, 'Article enregistré.')
                return redirect('article', sid=sid, pk=pk)
    else:
        art = get_object_or_404(Article, space=space, pk=pk, purged_at=None)
        form = ArticleForm(instance=art, space=space)
    return render(request, 'article.html', context(request, space, article=art, form=form))


@login_required
@require_http_methods(['GET', 'POST'])
def delete_articles(request, sid, pk=None):
    space = space_for(request, sid)
    if pk is not None:
        rows = [get_object_or_404(Article, space=space, pk=pk, purged_at=None)]
    elif request.method == 'POST':
        if request.POST.get('selection_token'):
            try: ids = set(read_action_token(request, space, 'article-selection', request.POST['selection_token'])['ids'])
            except (ValueError, KeyError, TypeError) as error: return HttpResponse(str(error), status=400)
        else:
            raw_ids = request.POST.getlist('articles')
            if not raw_ids or any(not value.isdecimal() or len(value) > 18 for value in raw_ids):
                return HttpResponse('Sélection invalide.', status=400)
            ids = set(map(int, raw_ids))
        rows = list(space.articles.filter(pk__in=ids, purged_at=None))
        if len(rows) != len(ids): return HttpResponse(status=404)
    else:
        rows = list(space.articles.filter(selection__user=request.user, deleted_at=None, purged_at=None, reserved_by=None))
    if not rows:
        messages.info(request, 'Sélectionnez au moins un article à supprimer.')
        return redirect('articles', sid=sid)
    if request.method == 'POST':
        if request.POST.get('confirm') != 'yes': return HttpResponse('Confirmation requise.', status=400)
        changed, blocked = services.trash_articles(space, [a.pk for a in rows])
        if changed: messages.success(request, f'{changed} article(s) déplacé(s) dans la corbeille. Ils ne réapparaîtront pas lors des prochaines collectes.')
        if blocked: messages.warning(request, f'{blocked} article(s) conservé(s) : utilisés dans un brouillon ou un envoi. Retirez-les du brouillon avant de les supprimer.')
        if not changed and not blocked: messages.info(request, 'Ces articles sont déjà dans la corbeille.')
        return redirect('articles', sid=sid)
    allowed = set(services.deletable_articles(Article.objects.filter(pk__in=[a.pk for a in rows])).values_list('pk', flat=True))
    token = action_token(request, space, 'article-selection', ids=[a.pk for a in rows])
    return render(request, 'delete_articles.html', context(request, space, rows=rows[:50], total_count=len(rows), remaining_count=max(0,len(rows)-50), allowed=allowed, deletable_count=len(allowed), selection_token=token))


@login_required
@require_POST
def restore_article(request, sid, pk):
    space = space_for(request, sid)
    with transaction.atomic():
        Space.objects.select_for_update().get(pk=space.pk)
        art = get_object_or_404(Article.objects.select_for_update(), space=space, pk=pk, purged_at=None)
        changed = Article.objects.filter(pk=art.pk, deleted_at__isnull=False, purged_at=None).update(deleted_at=None)
    messages.success(request, 'Article restauré. Son statut de diffusion est conservé.' if changed else 'Cet article est déjà restauré.')
    return redirect('/s/' + str(sid) + '/?state=trash')


@login_required
@require_POST
def selection(request, sid):
    space = space_for(request, sid)
    with transaction.atomic():
        Space.objects.select_for_update().get(pk=space.pk)
        if request.POST.get('clear'):
            Selection.objects.filter(user=request.user, article__space=space).delete()
        else:
            candidates = Article.objects.select_for_update().filter(space=space, deleted_at=None, purged_at=None, reserved_by=None)
            if request.POST.get('purpose') != 'delete': candidates = candidates.filter(distributed_at=None)
            art = get_object_or_404(candidates, pk=request.POST.get('article'))
            if request.POST.get('selected') == '1': Selection.objects.get_or_create(user=request.user, article=art)
            else: Selection.objects.filter(user=request.user, article=art).delete()
    if request.headers.get('X-Requested-With'):
        return JsonResponse(selection_stats(request.user, space))
    return redirect('articles', sid=sid)


@login_required
@require_POST
def select_all_articles(request, sid):
    space = space_for(request, sid)
    if request.GET.get('state') == 'trash': return HttpResponse('La corbeille ne peut pas être sélectionnée.', status=400)
    with transaction.atomic():
        Space.objects.select_for_update().get(pk=space.pk)
        results = article_results(space, request.GET).order_by().values('pk')
        ids = list(Article.objects.select_for_update().filter(space=space, pk__in=results, deleted_at=None, purged_at=None, reserved_by=None).order_by('pk').values_list('pk', flat=True))
        Selection.objects.filter(user=request.user, article__space=space).delete()
        Selection.objects.bulk_create([Selection(user=request.user, article_id=pk) for pk in ids], batch_size=200, ignore_conflicts=True)
    messages.success(request, f'{len(ids)} article(s) sélectionné(s), sur toutes les pages des résultats filtrés. La sélection précédente de cet espace a été remplacée.')
    target = reverse('articles', args=[sid])
    return redirect(target + ('?' + request.GET.urlencode() if request.GET else ''))


@login_required
@require_http_methods(['GET', 'POST'])
def empty_article_trash(request, sid):
    space = space_for(request, sid)
    if request.method == 'POST':
        if request.POST.get('confirm') != 'yes': return HttpResponse('Confirmation requise.', status=400)
        try:
            payload = read_action_token(request, space, 'empty-trash', request.POST.get('token', ''))
            cutoff = datetime.fromisoformat(payload['cutoff'])
        except (ValueError, KeyError, TypeError) as error: return HttpResponse(str(error), status=400)
        try:
            changed, blocked = services.empty_trash(space, cutoff)
            messages.success(request, f'{changed} article(s) supprimé(s) définitivement de la corbeille.')
            if blocked: messages.warning(request, f'{blocked} article(s) conservé(s) car utilisés dans un brouillon ou un envoi.')
        except ValueError as error: messages.error(request, str(error))
        return redirect(reverse('articles', args=[sid]) + '?state=trash')
    cutoff = timezone.now()
    rows = space.articles.filter(deleted_at__lte=cutoff, purged_at=None)
    token = action_token(request, space, 'empty-trash', cutoff=cutoff.isoformat())
    return render(request, 'empty_trash.html', context(request, space, total_count=rows.count(), rows=rows[:50], token=token))


@login_required
@require_http_methods(['GET', 'POST'])
def delete_watch_space(request, sid):
    space = space_for(request, sid)
    error = ''
    if request.method == 'POST':
        if request.POST.get('confirm') != 'yes': return HttpResponse('Confirmation requise.', status=400)
        try:
            name = services.delete_space(space, request.POST.get('space_name', ''))
        except ValueError as failure: error = str(failure)
        else:
            messages.success(request, f'L’espace « {name} » et son contenu ont été supprimés pour tous ses membres.')
            return redirect('spaces')
    return render(request, 'delete_space.html', context(request, space, error=error,
        article_count=space.articles.filter(purged_at=None).count(), source_count=space.sources.count(), axis_count=space.axes.count(),
        newsletter_count=space.newsletters.count(), recipient_count=space.recipients.count()))


@login_required
@require_POST
def collect_now(request, sid):
    space = space_for(request, sid)
    with transaction.atomic():
        locked = Space.objects.select_for_update().get(pk=space.pk)
        if locked.jobs.filter(kind='collect', status__in=['queued', 'running']).exists():
            messages.info(request, 'Une lecture des flux est déjà en attente ou en cours dans cet espace. Suivez son avancement ci-dessous.')
        elif not locked.sources.filter(enabled=True).exists():
            messages.warning(request, 'Ajoutez ou activez au moins une source RSS avant de lancer la veille.')
            return redirect('sources', sid=sid)
        else:
            services.queue_job(locked, 'collect', 0)
            messages.success(request, f'Veille lancée pour les {locked.sources.filter(enabled=True).count()} flux actifs de « {locked.name} ». Les équations de chaque axe seront appliquées ; retrouvez ensuite les nouveaux articles dans Articles.')
    return redirect('jobs', sid=sid)


@login_required
def collection_status(request, sid):
    space = space_for(request, sid)
    job = (space.jobs.filter(kind='collect', status__in=['queued', 'running']).first()
           or space.jobs.filter(kind='collect', object_id=0).first())
    response = JsonResponse({'job': None if job is None else {
        'id': job.pk, 'status': job.status, 'detail': job.detail,
        'progress': job.progress, 'updated': job.updated.isoformat(),
    }})
    response['Cache-Control'] = 'no-store'
    return response


@login_required
def sources(request, sid):
    space = space_for(request, sid)
    obj = get_object_or_404(Source, space=space, pk=request.GET['edit']) if request.GET.get('edit', '').isdigit() else None
    form = SourceForm(request.POST or None, instance=obj, space=space)
    sample = None
    if request.method == 'POST' and form.is_valid():
        if request.POST.get('action') == 'test':
            try:
                candidate = form.save(commit=False)
                sample, count = services.preview_source(candidate, list(form.cleaned_data['axes']))
                messages.success(request, f'{count} page(s) ou article(s) détecté(s). Aperçu des dix premiers au maximum, sans enregistrement ni historique.')
            except Exception as e: messages.error(request, str(e))
        else:
            form.save()
            messages.success(request, 'Source enregistrée.')
            return redirect('sources', sid=sid)
    return render(request, 'sources.html', context(request, space, form=form, rows=space.sources.prefetch_related('axes'), sample=sample, editing=obj))


@login_required
def source_history(request, sid, pk):
    import difflib, textwrap
    space = space_for(request, sid)
    source = get_object_or_404(Source, space=space, pk=pk)
    rows = list(source.snapshots.all()[:30])
    versions = []
    for row in rows:
        previous = source.snapshots.filter(url=row.url, pk__lt=row.pk).first()
        delta = '\n'.join(difflib.unified_diff(textwrap.wrap(previous.text, 100), textwrap.wrap(row.text, 100), fromfile='Version précédente', tofile='Nouvelle version', lineterm='')) if previous else ''
        versions.append({'snapshot': row, 'previous': previous, 'diff': delta[:20000]})
    return render(request, 'source_history.html', context(request, space, source=source, versions=versions))


@login_required
def axes(request, sid):
    space = space_for(request, sid)
    obj = get_object_or_404(Axis, space=space, pk=request.GET['edit']) if request.GET.get('edit', '').isdigit() else None
    form = AxisForm(request.POST or None, instance=obj)
    sample = None
    if request.method == 'POST' and form.is_valid():
        action = request.POST.get('action')
        if action == 'test':
            candidate = form.save(commit=False)
            sample = [{'article': art, 'retained': services.axis_result(candidate, art.title, art.excerpt, art.text), 'warning': 'Texte intégral absent du cache : lancez une collecte ou utilisez « Enregistrer et reclasser ».' if candidate.full_text and candidate.equation.strip() and not art.text else ''} for art in space.articles.filter(deleted_at=None)[:50]]
        else:
            axis = form.save(commit=False)
            axis.space = space
            axis.save()
            if action == 'reapply':
                services.queue_job(space, 'reclassify', axis.pk)
            messages.success(request, 'Axe enregistré.' + (' Reclassement programmé en arrière-plan ; suivez son avancement dans Traitements.' if action == 'reapply' else ''))
            return redirect('axes', sid=sid)
    return render(request, 'axes.html', context(request, space, form=form, rows=space.axes.all(), sample=sample, editing=obj))


@login_required
def recipients(request, sid):
    space = space_for(request, sid)
    obj = get_object_or_404(Recipient, space=space, pk=request.GET['edit']) if request.GET.get('edit', '').isdigit() else None
    form = RecipientForm(request.POST or None, instance=obj, space=space)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Destinataire enregistré.')
        return redirect('recipients', sid=sid)
    return render(request, 'recipients.html', context(request, space, form=form, rows=space.recipients.order_by('group', 'email'), editing=obj))


@login_required
@transaction.atomic
def preferences(request, sid):
    space = space_for(request, sid)
    if request.method == 'POST':
        # A concurrent settings save must not recreate a space being deleted.
        space = get_object_or_404(Space.objects.select_for_update().filter(members=request.user), pk=sid)
    form = SettingsForm(request.POST or None, request.FILES or None, instance=space)
    if request.method == 'POST' and form.is_valid():
        space = form.save(commit=False)
        if form.cleaned_data.get('clear_logo'):
            space.logo_data = ''
        if form.cleaned_data.get('logo'):
            import io, base64
            from PIL import Image
            image = Image.open(form.cleaned_data['logo']).convert('RGBA')
            image.thumbnail((480, 240))
            output = io.BytesIO()
            image.save(output, format='PNG')
            space.logo_data = 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode()
        space.next_run = services.next_collection(space)
        space.save()
        messages.success(request, 'Paramètres enregistrés.')
        return redirect('preferences', sid=sid)
    ollama = None
    if request.GET.get('diagnostic'):
        _, ollama = services.ollama_status(space)
    return render(request, 'preferences.html', context(request, space, form=form, ollama=ollama, oauth_configured=bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET), default_model=settings.OLLAMA_MODEL))


@login_required
def team(request, sid):
    space = space_for(request, sid)
    form = AccountForm(request.POST if request.method == 'POST' and request.POST.get('action') == 'create' else None)
    if request.method == 'POST':
        if request.POST.get('action') == 'create' and form.is_valid():
            user = form.save()
            space.members.add(user)
            messages.success(request, 'Compte créé et ajouté à cet espace. Transmettez son accès à votre collègue.')
            return redirect('team', sid=sid)
        elif request.POST.get('action') == 'add':
            user = User.objects.filter(username=request.POST.get('username', '')).first()
            if user:
                space.members.add(user)
                messages.success(request, 'Membre ajouté.')
            else: messages.error(request, 'Compte introuvable.')
    return render(request, 'team.html', context(request, space, form=form))


@login_required
def jobs(request, sid):
    space = space_for(request, sid)
    if request.method == 'POST':
        job = get_object_or_404(Job, space=space, pk=request.POST.get('job'), status='failed')
        if job.kind != 'send':
            services.queue_job(space, job.kind, job.object_id)
            messages.success(request, 'Nouvelle tentative programmée.')
        return redirect('jobs', sid=sid)
    return render(request, 'jobs.html', context(request, space, rows=space.jobs.all()[:100]))


@login_required
def newsletters(request, sid):
    space = space_for(request, sid)
    qs = space.newsletters.all()
    archive = request.GET.get('archive') == '1'
    qs = qs.filter(status='sent') if archive else qs.exclude(status='sent')
    if request.GET.get('q'): qs = qs.filter(Q(title__icontains=request.GET['q']) | Q(intro__icontains=request.GET['q']))
    return render(request, 'newsletters.html', context(request, space, rows=qs, archive=archive))


@login_required
@require_POST
def create_letter(request, sid):
    space = space_for(request, sid)
    with transaction.atomic():
        Space.objects.select_for_update().get(pk=space.pk)
        selection = list(Article.objects.select_for_update().filter(space=space, pk__in=Selection.objects.filter(user=request.user).values('article_id'), deleted_at=None, purged_at=None, distributed_at=None, reserved_by=None).order_by('pk'))
        if not selection:
            messages.error(request, 'Sélectionnez au moins un article disponible.')
            return redirect('articles', sid=sid)
        letter = Newsletter.objects.create(space=space, title=f'{space.name} — {timezone.localdate():%d.%m.%Y}', subject=f'Votre veille : {space.name}')
        for index, art in enumerate(selection):
            item = NewsletterItem.objects.create(newsletter=letter, article=art, axis=art.axes.first(), position=index)
            services.queue_job(space, 'summary', item.pk)
        Selection.objects.filter(user=request.user, article__in=selection).delete()
    return redirect('letter', sid=sid, pk=letter.pk)


@login_required
def letter(request, sid, pk):
    space = space_for(request, sid)
    letter = get_object_or_404(Newsletter, space=space, pk=pk)
    ajax = bool(request.headers.get('X-Requested-With'))
    if request.method == 'POST':
        with transaction.atomic():
            letter = Newsletter.objects.select_for_update().get(pk=letter.pk)
            if letter.status != 'draft': return JsonResponse({'error': 'Ce numéro est verrouillé.'}, status=409)
            if str(letter.version) != request.POST.get('version'):
                if ajax: return JsonResponse({'error': 'Le brouillon a changé. Rechargez la page pour consulter la version récente.'}, status=409)
                messages.error(request, 'Le brouillon a changé. Vos modifications n’ont pas été appliquées ; consultez la version récente.')
            else:
                title = request.POST.get('title', '').strip()
                subject = request.POST.get('subject', '').strip()
                if not title or not subject or len(title) > 200 or len(subject) > 200 or '\n' in subject or '\r' in subject:
                    return JsonResponse({'error': 'Titre et objet requis (200 caractères maximum).'}, status=400)
                letter.title, letter.subject, letter.intro = title, subject, request.POST.get('intro', '')[:20000]
                letter.version += 1
                letter.save()
                letter.recipients.set(space.recipients.filter(pk__in=[x for x in request.POST.getlist('recipients') if x.isdigit()], enabled=True))
                if ajax: return JsonResponse({'version': letter.version, 'saved': True})
                messages.success(request, 'Brouillon enregistré.')
        return redirect('letter', sid=sid, pk=pk)
    return render(request, 'letter.html', context(request, space, letter=letter, items=letter.items.select_related('article', 'axis'), axes=space.axes.all(), recipients=space.recipients.filter(enabled=True).order_by('group', 'name', 'email'), chosen=set(letter.recipients.values_list('pk', flat=True))))


@login_required
@require_POST
def edit_item(request, sid, pk, item_id):
    space = space_for(request, sid)
    with transaction.atomic():
        letter = get_object_or_404(Newsletter.objects.select_for_update(), space=space, pk=pk)
        item = get_object_or_404(NewsletterItem, newsletter=letter, pk=item_id)
        if letter.status != 'draft': return HttpResponse('Ce numéro est verrouillé.', status=409)
        action = request.POST.get('action', 'save')
        if str(item.version) != request.POST.get('version'):
            messages.error(request, 'Cet article a été modifié ou généré. Rechargez sa version récente avant de le corriger.')
            return redirect('letter', sid=sid, pk=pk)
        if action == 'remove': item.delete()
        elif action == 'generate':
            item.edited = False
            item.version += 1
            item.save()
            services.queue_job(space, 'summary', item.pk)
        else:
            item.summary = request.POST.get('summary', '')[:20000]
            item.edited = True
            item.position = max(0, min(int(request.POST.get('position', '0')) if request.POST.get('position', '').isdigit() else 0, 9999))
            item.axis = space.axes.filter(pk=request.POST.get('axis')).first() if request.POST.get('axis', '').isdigit() else None
            item.error = ''
            item.version += 1
            item.save()
        letter.version += 1
        letter.save(update_fields=['version'])
    return redirect('letter', sid=sid, pk=pk)


@login_required
def preview(request, sid, pk):
    space = space_for(request, sid)
    letter = get_object_or_404(Newsletter, space=space, pk=pk)
    content = letter.archive_html if letter.status != 'draft' and letter.archive_html else services.render_newsletter(letter)
    response = HttpResponse(content)
    response['Content-Security-Policy'] = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"
    if request.GET.get('download'): response['Content-Disposition'] = f'attachment; filename="newsletter-{pk}.html"'
    return response


@login_required
@require_POST
def letter_action(request, sid, pk):
    space = space_for(request, sid)
    letter = get_object_or_404(Newsletter, space=space, pk=pk)
    action = request.POST.get('action')
    try:
        if action in ('send', 'manual'):
            if request.POST.get('confirm') != 'yes': raise ValueError('Confirmez la diffusion après avoir vérifié l’aperçu et les destinataires.')
            services.prepare_delivery(letter.pk, manual=action == 'manual', expected_version=request.POST.get('letter_version', ''))
            messages.success(request, 'Newsletter marquée comme diffusée.' if action == 'manual' else 'Envoi programmé. Les articles sont réservés pendant le traitement.')
        elif action == 'test':
            if letter.status != 'draft': raise ValueError('Le test est réservé aux brouillons.')
            email = request.user.email
            if not email: raise ValueError('Ajoutez votre adresse e-mail au compte pour recevoir un test.')
            # Tests are jobs as well; never send during navigation.
            if not space.gmail_token: raise ValueError('Connectez Gmail dans les paramètres avant d’envoyer un test.')
            services.queue_job(space, 'test', letter.pk, payload={'email': email})
            messages.success(request, 'Test programmé vers votre adresse de compte. Les articles restent disponibles.')
        elif action in ('resolve_sent', 'resolve_unsent'):
            if request.POST.get('confirm') != 'yes': raise ValueError('Confirmez avoir vérifié le dossier Envoyés dans Gmail.')
            with transaction.atomic():
                locked = Newsletter.objects.select_for_update().get(pk=pk)
                if locked.status != 'uncertain': raise ValueError('Ce numéro ne nécessite pas de résolution.')
                locked.status = 'sent' if action == 'resolve_sent' else 'draft'
                locked.sent_at = timezone.now() if action == 'resolve_sent' else None
                locked.error = ''
                locked.save()
                Article.objects.filter(reserved_by=locked).update(reserved_by=None, distributed_at=locked.sent_at)
            messages.success(request, 'État de diffusion mis à jour.')
    except (ValueError, IntegrityError) as e:
        messages.error(request, str(e))
    return redirect('letter', sid=sid, pk=pk)


@login_required
def gmail_connect(request, sid):
    space = space_for(request, sid)
    if request.method == 'POST' and request.POST.get('disconnect'):
        space.gmail_token, space.sender = '', ''
        space.save(update_fields=['gmail_token', 'sender'])
        messages.success(request, 'Connexion Gmail supprimée de cet espace.')
        return redirect('preferences', sid=sid)
    if request.method != 'POST': return HttpResponse(status=405)
    if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
        messages.error(request, 'Renseignez les identifiants Google de l’installation ; consultez le guide Gmail.')
        return redirect('preferences', sid=sid)
    state = secrets.token_urlsafe(32)
    request.session['gmail_oauth'] = {'state': state, 'space': sid, 'time': timezone.now().timestamp()}
    return redirect('https://accounts.google.com/o/oauth2/v2/auth?' + urlencode({'client_id': settings.GOOGLE_CLIENT_ID, 'redirect_uri': settings.PUBLIC_URL + '/gmail/retour/', 'response_type': 'code', 'scope': 'openid email https://www.googleapis.com/auth/gmail.send', 'state': state, 'access_type': 'offline', 'prompt': 'consent'}))


@login_required
def gmail_callback(request):
    flow = request.session.pop('gmail_oauth', {})
    if not flow or not secrets.compare_digest(flow.get('state', ''), request.GET.get('state', '')) or timezone.now().timestamp() - flow.get('time', 0) > 600:
        return HttpResponse('Autorisation expirée ou invalide. Recommencez depuis les paramètres.', status=400)
    space = space_for(request, flow['space'])
    try:
        if not request.GET.get('code'): raise ValueError('Autorisation annulée.')
        r = requests.post('https://oauth2.googleapis.com/token', data={'client_id': settings.GOOGLE_CLIENT_ID, 'client_secret': settings.GOOGLE_CLIENT_SECRET, 'redirect_uri': settings.PUBLIC_URL + '/gmail/retour/', 'code': request.GET['code'], 'grant_type': 'authorization_code'}, timeout=20)
        r.raise_for_status()
        token = r.json()
        if not token.get('refresh_token'): raise ValueError('Autorisation hors ligne absente. Reconnectez le compte.')
        identity = requests.get('https://openidconnect.googleapis.com/v1/userinfo', headers={'Authorization': 'Bearer ' + token['access_token']}, timeout=15)
        identity.raise_for_status()
        profile = identity.json()
        if not profile.get('email_verified'): raise ValueError('Adresse Gmail non vérifiée.')
        space.sender = profile['email']
        space.gmail_token = services.encrypt({'refresh_token': token['refresh_token']})
        space.save(update_fields=['sender', 'gmail_token'])
        messages.success(request, 'Gmail connecté à cet espace.')
    except Exception:
        messages.error(request, 'Connexion Gmail impossible. Vérifiez la configuration et réessayez.')
    return redirect('preferences', sid=space.pk)


def health(request):
    try:
        Space.objects.exists()
        return JsonResponse({'status': 'ok'})
    except Exception:
        return JsonResponse({'status': 'unavailable'}, status=503)
