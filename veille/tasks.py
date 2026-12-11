from datetime import timedelta
from huey import crontab
from huey.contrib.djhuey import db_task, db_periodic_task, lock_task
from django.db import transaction
from django.utils import timezone
from .models import Job, Space, Newsletter, NewsletterItem, Article
from . import services


@db_task(priority=10)
@lock_task('single-ai')
def ai_job(job_id):
    run_job(job_id)


@db_task(priority=20)
def execute_job(job_id):
    job = Job.objects.filter(pk=job_id, status='queued').first()
    if not job: return
    if job.kind in ['summary', 'keywords']:
        ai_job.schedule(args=(job_id,), delay=0, priority=0 if job.kind == 'keywords' else 15)
    else:
        run_job(job_id)


def run_job(job_id):
    candidate = Job.objects.filter(pk=job_id, status='queued').values('space_id').first()
    if not candidate: return
    with transaction.atomic():
        # Deleting a space or emptying its trash uses the same gate. Queued
        # callbacks for a deleted space then safely become no-ops.
        space = Space.objects.select_for_update().filter(pk=candidate['space_id']).first()
        if not space: return
        if not Job.objects.filter(pk=job_id, status='queued').update(status='running', updated=timezone.now()): return
        job = Job.objects.select_related('space').get(pk=job_id)
    try:
        detail = 'Terminé.'
        if job.kind == 'collect':
            def progress(event):
                Job.objects.filter(pk=job.pk).update(detail=event['message'], progress=event, updated=timezone.now())
            detail = services.collect(job.space, job.object_id or None, progress=progress)
        elif job.kind == 'reclassify':
            detail = services.reclassify(job.space.axes.get(pk=job.object_id))
        elif job.kind == 'summary':
            item = NewsletterItem.objects.select_related('article__space', 'newsletter').get(pk=job.object_id, newsletter__space=job.space)
            try: services.summarize(item)
            except Exception:
                NewsletterItem.objects.filter(pk=item.pk).update(error='Génération impossible. Vérifiez Ollama ou rédigez le résumé.')
                raise
        elif job.kind == 'keywords':
            article = Article.objects.filter(pk=job.object_id, space=job.space, deleted_at=None).first()
            if article and job.space.auto_keywords and not article.keywords:
                result = services.generate(job.space, 'Propose au maximum 5 mots-clés séparés par des virgules, sans autre texte.\n<article>' + article.title + '\n' + article.excerpt[:4000] + '</article>')
                Article.objects.filter(pk=article.pk, keywords='').update(keywords=result[:500])
        elif job.kind == 'send': services.deliver(Newsletter.objects.select_related('space').get(pk=job.object_id, space=job.space))
        elif job.kind == 'test':
            import requests
            letter = Newsletter.objects.select_related('space').get(pk=job.object_id, space=job.space)
            access, raw = services.send_message(job.space, services.render_newsletter(letter), '[TEST] ' + letter.subject, [job.payload['email']])
            response = requests.post('https://gmail.googleapis.com/gmail/v1/users/me/messages/send', headers={'Authorization': 'Bearer ' + access}, json={'raw': raw}, timeout=(5, 60))
            response.raise_for_status()
            detail = 'Test envoyé. Les articles restent disponibles.'
        job.status, job.detail = 'done', detail
    except Exception as e:
        job.status, job.detail = 'failed', str(e)[:700]
    job.save(update_fields=['status', 'detail', 'updated'])


@db_periodic_task(crontab(minute='*'))
def dispatch_due():
    now = timezone.now()
    # A killed worker may have sent a message before losing its DB connection.
    for job in Job.objects.filter(status='running', updated__lt=now - timedelta(minutes=15)):
        if job.kind == 'send':
            Newsletter.objects.filter(pk=job.object_id, status='sending').update(status='uncertain', error='Traitement interrompu. Vérifiez Gmail.')
            job.status = 'failed'
            job.detail = 'Envoi à vérifier.'
        else:
            job.status = 'queued'
        job.save()
    for space in Space.objects.filter(enabled=True):
        with transaction.atomic():
            locked = Space.objects.select_for_update().filter(pk=space.pk).first()
            if not locked: continue
            if locked.next_run is None or locked.next_run <= now:
                services.queue_job(locked, 'collect', 0)
                locked.next_run = services.next_collection(locked, now)
                locked.save(update_fields=['next_run'])
    for job in Job.objects.filter(status='queued').order_by('created')[:100]:
        execute_job(job.pk)
