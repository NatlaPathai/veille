import io
import json
import socket
import zipfile
import requests
from datetime import datetime, timezone as dt_timezone
from django.conf import settings
from datetime import timedelta
from unittest.mock import patch, Mock
from django.test import TestCase, SimpleTestCase, override_settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.template.loader import get_template
from django.utils import timezone
from .boolean import matches, parse, EquationError
from .network import canonical_url, public_get
from .models import Space, Source, Axis, Article, Newsletter, NewsletterItem, Recipient, Selection, Job
from . import services

FEED = b'''<?xml version="1.0"?><rss version="2.0"><channel><title>Test</title><link>https://example.org</link><description>Tests</description><item><guid>stable-1</guid><title>IA et enseignement</title><link>https://example.org/article?utm_source=rss</link><description>Une pratique pedagogique et un outil.</description><pubDate>Wed, 25 Nov 2026 08:00:00 GMT</pubDate></item></channel></rss>'''


class BooleanTests(SimpleTestCase):
    def test_precedence(self):
        self.assertTrue(matches('a OR b AND c', 'a'))
        self.assertFalse(matches('(a OR b) AND c', 'a'))
        self.assertTrue(matches('a AND NOT b', 'a c'))

    def test_accents_phrase_truncation_and_boundaries(self):
        self.assertTrue(matches('"haute école" AND pédagog*', 'HAUTE ECOLE et pédagogiques'))
        self.assertFalse(matches('IA', 'social formation'))
        self.assertTrue(matches('IA', 'Une IA.'))
        self.assertFalse(matches('formation', 'formations'))
        self.assertTrue(matches('', 'Anything'))

    def test_invalid(self):
        for expression in ['a b', '(a OR b', 'a AND', '"incomplete', '""', '*', 'ab*cd', ')', 'OR test', '()']:
            with self.subTest(expression=expression), self.assertRaises(EquationError): parse(expression)


class NetworkTests(SimpleTestCase):
    def test_url_normalization(self):
        self.assertEqual(canonical_url('https://Example.org/a?utm_source=x&id=1#top'), 'https://example.org/a?id=1')
        for url in ['file:///etc/passwd', 'javascript:alert(1)', 'https://user:password@example.org']:
            with self.assertRaises(ValueError): canonical_url(url)

    @patch('veille.network.socket.getaddrinfo')
    def test_private_network_blocked(self, dns):
        for ip in ['127.0.0.1', '10.0.0.1', '169.254.169.254', '::1']:
            dns.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 80))]
            with self.subTest(ip=ip), self.assertRaises(ValueError): public_get('http://example.org')

    @patch('veille.network.urllib3.HTTPSConnectionPool')
    @patch('veille.network.socket.getaddrinfo')
    def test_dns_is_pinned_and_limit_enforced(self, dns, pool):
        dns.return_value = [(2, 1, 6, '', ('93.184.216.34', 443))]
        response = pool.return_value.request.return_value
        response.status = 200
        response.stream.return_value = iter([b'123456'])
        with self.assertRaises(ValueError): public_get('https://example.org', limit=3)
        self.assertEqual(pool.call_args.args[0], '93.184.216.34')
        self.assertEqual(pool.call_args.kwargs['assert_hostname'], 'example.org')


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class AppTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('alice', 'alice@example.org', 'Strong-Test-Pass-17')
        self.other = User.objects.create_user('bob', 'bob@example.org', 'Strong-Test-Pass-18')
        self.space = Space.objects.create(name='Éducation', enabled=False, auto_keywords=False)
        self.space.members.add(self.user)
        self.private = Space.objects.create(name='Privé', enabled=False)
        self.private.members.add(self.other)
        self.axis = Axis.objects.create(space=self.space, name='Pratiques', equation='IA AND enseignement')
        self.source = Source.objects.create(space=self.space, name='Test', url='https://example.org/feed')
        self.source.axes.add(self.axis)
        self.article = Article.objects.create(space=self.space, title='Un article', url='https://example.org/a', excerpt='Un extrait.')
        self.article.axes.add(self.axis)
        self.article.sources.add(self.source)
        self.client.force_login(self.user)

    def make_letter(self):
        letter = Newsletter.objects.create(space=self.space, title='Numéro', subject='Objet')
        NewsletterItem.objects.create(newsletter=letter, article=self.article, axis=self.axis, summary='Résumé vérifié.')
        return letter

    def test_every_screen_renders(self):
        letter = self.make_letter()
        paths = ['/', f'/s/{self.space.pk}/', f'/s/{self.space.pk}/?view=list', f'/s/{self.space.pk}/article/{self.article.pk}/']
        paths += [f'/s/{self.space.pk}/{x}/' for x in ['sources', 'axes', 'destinataires', 'parametres', 'equipe', 'taches', 'newsletters']]
        paths += [f'/s/{self.space.pk}/newsletters/{letter.pk}/', f'/s/{self.space.pk}/newsletters/{letter.pk}/apercu/']
        for path in paths:
            with self.subTest(path=path): self.assertEqual(self.client.get(path).status_code, 200)

    def test_space_isolation_and_method_protection(self):
        for endpoint in ['', 'sources/', 'axes/', 'destinataires/', 'parametres/', 'equipe/', 'taches/', 'newsletters/']:
            self.assertEqual(self.client.get(f'/s/{self.private.pk}/' + endpoint).status_code, 404)
        self.assertEqual(self.client.post(f'/s/{self.private.pk}/collecter/').status_code, 404)
        self.assertEqual(self.client.get(f'/s/{self.space.pk}/collecter/').status_code, 405)

    def test_selection_does_not_cross_spaces(self):
        art = Article.objects.create(space=self.private, title='Secret', url='https://example.org/secret')
        response = self.client.post(f'/s/{self.space.pk}/selection/', {'article': art.pk, 'selected': '1'})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Selection.objects.exists())

    def test_axis_foreign_key_rejected(self):
        foreign = Axis.objects.create(space=self.private, name='Secret')
        response = self.client.post(f'/s/{self.space.pk}/sources/', {'name':'X', 'url':'https://example.org/x', 'axes':[foreign.pk], 'enabled':'on'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Source.objects.filter(name='X').exists())

    @patch('veille.services.public_get', return_value=FEED)
    def test_collect_dedup_and_multiple_axes(self, fetch):
        axis2 = Axis.objects.create(space=self.space, name='Outils', equation='outil*')
        self.source.axes.add(axis2)
        services.collect(self.space)
        services.collect(self.space)
        article = Article.objects.get(space=self.space, url='https://example.org/article')
        self.assertEqual(article.axes.count(), 2)
        self.assertEqual(Article.objects.filter(space=self.space).count(), 2)
        self.assertEqual(article.published.year, 2026)

    @patch('veille.services.public_get', return_value=FEED.replace(b'IA et enseignement', b'Autre sujet'))
    def test_filters_reject_unmatched(self, fetch):
        services.collect(self.space)
        self.assertEqual(self.space.articles.count(), 1)

    @patch('veille.services.public_get', side_effect=ValueError('HTTP 503'))
    def test_source_failure_is_visible(self, fetch):
        services.collect(self.space)
        self.source.refresh_from_db()
        self.assertIn('503', self.source.error)

    def test_duplicate_url_is_prevented_in_same_space(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Article.objects.create(space=self.space, title='Duplicate', url=self.article.url)
        Article.objects.create(space=self.private, title='Independent', url=self.article.url)

    def test_selection_persists_and_clear(self):
        self.client.post(f'/s/{self.space.pk}/selection/', {'article': self.article.pk, 'selected':'1'})
        self.assertEqual(Selection.objects.get().user, self.user)
        self.client.post(f'/s/{self.space.pk}/selection/', {'clear':'1'})
        self.assertFalse(Selection.objects.exists())

    def test_create_letter_one_item_even_with_multiple_axes(self):
        self.article.axes.add(Axis.objects.create(space=self.space, name='Second axe'))
        Selection.objects.create(user=self.user, article=self.article)
        self.client.post(f'/s/{self.space.pk}/newsletters/creer/')
        self.assertEqual(NewsletterItem.objects.count(), 1)
        self.assertEqual(Job.objects.get().kind, 'summary')
        self.assertFalse(Selection.objects.exists())

    def test_editor_conflict_and_recipient_isolation(self):
        letter = self.make_letter()
        stranger = Recipient.objects.create(space=self.private, email='private@example.org')
        url = f'/s/{self.space.pk}/newsletters/{letter.pk}/'
        response = self.client.post(url, {'version':0, 'title':'overwrite', 'subject':'X'}, HTTP_X_REQUESTED_WITH='fetch')
        self.assertEqual(response.status_code, 409)
        response = self.client.post(url, {'version':1, 'title':'Valid', 'subject':'New', 'recipients':[str(stranger.pk)]}, HTTP_X_REQUESTED_WITH='fetch')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(letter.recipients.exists())

    def test_item_conflict_protects_summary(self):
        letter = self.make_letter(); item = letter.items.get()
        self.client.post(f'/s/{self.space.pk}/newsletters/{letter.pk}/article/{item.pk}/', {'version':'0', 'summary':'Overwrite'})
        item.refresh_from_db(); self.assertEqual(item.summary, 'Résumé vérifié.')

    def test_manual_distribution_freezes_archive_and_hides_article(self):
        letter = self.make_letter()
        services.prepare_delivery(letter.pk, manual=True)
        letter.refresh_from_db(); self.article.refresh_from_db()
        self.assertEqual(letter.status, 'sent')
        self.assertIsNotNone(self.article.distributed_at)
        old = letter.archive_html
        self.article.title = 'Changed later'; self.article.save()
        response = self.client.get(f'/s/{self.space.pk}/newsletters/{letter.pk}/apercu/')
        self.assertEqual(response.content.decode(), old)
        response = self.client.get(f'/s/{self.space.pk}/')
        self.assertNotContains(response, 'Changed later')
        other = self.make_letter()
        with self.assertRaises(ValueError): services.prepare_delivery(other.pk, manual=True)

    def test_export_never_blocks_articles(self):
        letter = self.make_letter()
        response = self.client.get(f'/s/{self.space.pk}/newsletters/{letter.pk}/apercu/?download=1')
        self.assertEqual(response.status_code, 200)
        self.article.refresh_from_db(); self.assertIsNone(self.article.distributed_at)

    def test_confirmation_required(self):
        letter = self.make_letter()
        self.client.post(f'/s/{self.space.pk}/newsletters/{letter.pk}/action/', {'action':'manual'})
        letter.refresh_from_db(); self.assertEqual(letter.status, 'draft')

    def test_stale_delivery_confirmation_is_rejected(self):
        letter = self.make_letter()
        with self.assertRaises(ValueError):
            services.prepare_delivery(letter.pk, manual=True, expected_version=0)
        letter.refresh_from_db(); self.assertEqual(letter.status, 'draft')

    def test_manual_delivery_from_browser_action(self):
        letter = self.make_letter()
        self.client.post(f'/s/{self.space.pk}/newsletters/{letter.pk}/action/', {'action':'manual','confirm':'yes','letter_version':letter.version})
        letter.refresh_from_db(); self.assertEqual(letter.status, 'sent')

    @patch('veille.services.requests.post')
    @patch('veille.services.send_message', return_value=('token', 'message'))
    def test_test_email_job_does_not_block_articles(self, message, post):
        from .tasks import run_job
        letter = self.make_letter()
        self.space.gmail_token = 'configured'; self.space.save()
        self.client.post(f'/s/{self.space.pk}/newsletters/{letter.pk}/action/', {'action':'test'})
        job = Job.objects.get(kind='test')
        self.assertEqual(job.payload['email'], self.user.email)
        run_job(job.pk)
        self.article.refresh_from_db(); letter.refresh_from_db()
        self.assertIsNone(self.article.distributed_at); self.assertEqual(letter.status, 'draft')
        self.assertEqual(message.call_args.args[3], [self.user.email])

    def test_ai_task_can_be_dispatched_through_huey(self):
        from .tasks import execute_job, ai_job
        letter=self.make_letter()
        job=Job.objects.create(space=self.space,kind='summary',object_id=letter.items.get().pk)
        with patch.object(ai_job.huey,'enqueue') as enqueue:
            execute_job.call_local(job.pk)
            self.assertTrue(enqueue.called)
            self.assertEqual(enqueue.call_args.args[0].args,(job.pk,))

    def test_invalid_settings_are_not_saved(self):
        data={'name':'X','cron':'every monday','timezone':'Invalid/Zone','color':'red'}
        response=self.client.post(f'/s/{self.space.pk}/parametres/',data)
        self.assertEqual(response.status_code,200)
        self.space.refresh_from_db(); self.assertEqual(self.space.name,'Éducation')

    def test_simple_schedule_configuration(self):
        data={'name':'Éducation','frequency':'weekly','weekday':'6','collection_time':'09:30','timezone':'Europe/Zurich','color':'#166f64','enabled':'on'}
        response=self.client.post(f'/s/{self.space.pk}/parametres/',data)
        self.assertEqual(response.status_code,302)
        self.space.refresh_from_db(); self.assertEqual(self.space.cron,'30 9 * * 6')

    def test_logo_is_sanitized_and_embedded(self):
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        output=io.BytesIO(); Image.new('RGB',(20,10),'green').save(output,format='PNG')
        logo=SimpleUploadedFile('logo.png',output.getvalue(),content_type='image/png')
        data={'name':'Éducation','frequency':'daily','collection_time':'08:00','timezone':'Europe/Zurich','color':'#166f64','logo':logo}
        response=self.client.post(f'/s/{self.space.pk}/parametres/',data)
        self.assertEqual(response.status_code,302)
        self.space.refresh_from_db(); self.assertTrue(self.space.logo_data.startswith('data:image/png;base64,'))
        letter=self.make_letter()
        self.assertIn('Logo Éducation',services.render_newsletter(letter))

    @patch('veille.services.gmail_access',return_value='fake-access')
    def test_gmail_logo_uses_inline_attachment(self, access):
        import base64
        from email import policy
        from email.parser import BytesParser
        self.space.sender='sender@example.org'
        _,encoded=services.send_message(self.space,'<img src="data:image/png;base64,aGVsbG8=">','Objet',['recipient@example.org'])
        message=BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(encoded))
        self.assertNotIn('data:image',message.get_body(preferencelist=('html',)).get_content())
        self.assertIn('cid:logo@athena.local',message.get_body(preferencelist=('html',)).get_content())

    def test_logo_rejects_svg(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        logo=SimpleUploadedFile('logo.svg',b'<svg onload="alert(1)"></svg>',content_type='image/svg+xml')
        data={'name':'Éducation','frequency':'daily','collection_time':'08:00','timezone':'Europe/Zurich','color':'#166f64','logo':logo}
        response=self.client.post(f'/s/{self.space.pk}/parametres/',data)
        self.assertEqual(response.status_code,200)
        self.space.refresh_from_db(); self.assertEqual(self.space.logo_data,'')

    def test_health_endpoint(self):
        self.assertEqual(self.client.get('/sante/').json(), {'status':'ok'})

    @patch('veille.services.ollama_status')
    @patch('veille.services.read_feed')
    def test_collection_without_ai_never_contacts_ollama(self, feed, status):
        feed.return_value=services.feedparser.parse(FEED)
        services.collect(self.space)
        status.assert_not_called()
        self.assertFalse(Job.objects.filter(kind='keywords').exists())

    @patch('veille.services.ollama_status',return_value=(False,'Modèle absent.'))
    @patch('veille.services.read_feed')
    def test_missing_model_does_not_fail_collection_or_queue_keywords(self, feed, status):
        self.space.auto_keywords=True
        feed.return_value=services.feedparser.parse(FEED)
        result=services.collect(self.space)
        self.assertIn('Modèle absent',result)
        self.assertTrue(Article.objects.filter(url='https://example.org/article').exists())
        self.assertFalse(Job.objects.filter(kind='keywords').exists())
        status.assert_called_once()

    @patch('veille.services.requests.Session')
    def test_ollama_empty_model_list_is_explained(self, session):
        session.return_value.get.return_value.json.return_value={'models':[]}
        ready,message=services.ollama_status(self.space)
        self.assertFalse(ready); self.assertIn('pas installé',message)

    @patch('veille.services.requests.Session')
    def test_ollama_selected_model_is_ready(self, session):
        session.return_value.get.return_value.json.return_value={'models':[{'name':settings.OLLAMA_MODEL}]}
        self.assertTrue(services.ollama_status(self.space)[0])

    @patch('veille.services.requests.Session')
    def test_model_not_found_error_is_actionable(self, session):
        session.return_value.post.return_value.status_code=404
        with self.assertRaisesMessage(ValueError,'introuvable dans Ollama'):
            services.generate(self.space,'test')

    @patch('veille.services.read_feed')
    def test_collection_reports_progress(self, feed):
        feed.return_value=services.feedparser.parse(FEED)
        events=[]
        services.collect(self.space,progress=events.append)
        self.assertTrue(any('1/1' in event['message'] for event in events))
        self.assertEqual(events[0]['stage'],'discovering')
        self.assertIsNone(events[0]['total'])
        self.assertEqual(events[-1]['stage'],'complete')
        self.assertEqual(events[-1]['examined'],1)
        self.assertEqual(events[-1]['retained'],1)
        self.assertEqual(events[-1]['added'],1)
        self.assertEqual(events[-1]['total'],1)

    @patch('veille.services.read_feed')
    def test_progress_counts_retained_uniquely_and_new_separately(self, feed):
        feed.return_value=services.feedparser.parse(FEED)
        second=Source.objects.create(space=self.space,name='Second',url='https://example.org/feed2')
        second.axes.add(self.axis)
        snapshots=[]
        services.collect(self.space,progress=snapshots.append)
        self.assertEqual(snapshots[-1]['examined'],2)
        self.assertEqual(snapshots[-1]['total'],2)
        self.assertEqual(snapshots[-1]['retained'],1)
        self.assertEqual(snapshots[-1]['added'],1)
        services.collect(self.space,progress=snapshots.append)
        self.assertEqual(snapshots[-1]['retained'],1)
        self.assertEqual(snapshots[-1]['added'],0)

    @patch('veille.services.read_feed')
    def test_progress_counts_rejected_articles_as_examined(self, feed):
        feed.return_value=services.feedparser.parse(FEED)
        self.axis.equation='inexistant'; self.axis.save()
        snapshots=[]
        services.collect(self.space,progress=snapshots.append)
        self.assertEqual(snapshots[-1]['examined'],1)
        self.assertEqual(snapshots[-1]['retained'],0)
        self.assertEqual(snapshots[-1]['added'],0)

    @patch('veille.services.read_feed',side_effect=ValueError('HTTP 503'))
    def test_progress_reports_failed_feed_without_invented_total(self, feed):
        snapshots=[]
        services.collect(self.space,progress=snapshots.append)
        self.assertEqual(snapshots[-1]['total'],0)
        self.assertEqual(snapshots[-1]['examined'],0)
        self.assertTrue(snapshots[-1]['warnings'])

    @patch('veille.services.read_feed')
    def test_worker_persists_progress_until_job_finishes(self, feed):
        from .tasks import run_job
        feed.return_value=services.feedparser.parse(FEED)
        job=Job.objects.create(space=self.space,kind='collect',object_id=0)
        run_job(job.pk)
        job.refresh_from_db()
        self.assertEqual(job.status,'done')
        self.assertEqual(job.progress['stage'],'complete')
        self.assertEqual(job.progress['examined'],1)
        data=self.client.get(f'/s/{self.space.pk}/collecte/etat/').json()['job']
        self.assertEqual(data['id'],job.pk)
        self.assertEqual(data['progress']['retained'],1)

    def test_live_progress_is_scoped_to_members_of_space(self):
        Job.objects.create(space=self.private,kind='collect',object_id=0,progress={'examined':987})
        self.assertEqual(self.client.get(f'/s/{self.private.pk}/collecte/etat/').status_code,404)
        response=self.client.get(f'/s/{self.space.pk}/collecte/etat/')
        self.assertIsNone(response.json()['job'])
        self.assertEqual(response['Cache-Control'],'no-store')
        self.client.logout()
        self.assertEqual(self.client.get(f'/s/{self.space.pk}/collecte/etat/').status_code,302)

    def test_live_progress_prefers_running_collection_over_history(self):
        running=Job.objects.create(space=self.space,kind='collect',object_id=0,status='running',progress={'examined':2,'total':10})
        Job.objects.create(space=self.space,kind='collect',object_id=1,status='done')
        response=self.client.get(f'/s/{self.space.pk}/collecte/etat/')
        self.assertEqual(response.json()['job']['id'],running.pk)

    def test_page_prefetch_is_parallel_and_deduplicated(self):
        import threading
        barrier=threading.Barrier(4)
        def fetch(url):
            barrier.wait(timeout=4)
            return 'Texte de '+url
        urls=[f'https://example.org/{i}' for i in range(4)]
        with patch('veille.services.extract_article_text',side_effect=fetch) as extract:
            texts=services.ArticleTexts()
            texts.prefetch(urls+[urls[0]])
            self.assertEqual(extract.call_count,4)
            self.assertTrue(all(texts.get(url)==('Texte de '+url,'') for url in urls))

    @patch('veille.services.public_get',return_value=FEED)
    def test_manual_watch_reads_all_active_sources_in_space(self, fetch):
        from .tasks import run_job
        source2=Source.objects.create(space=self.space,name='Second',url='https://example.org/feed2')
        source2.axes.add(self.axis)
        Source.objects.create(space=self.space,name='Pause',url='https://example.org/paused',enabled=False)
        Source.objects.create(space=self.private,name='Autre espace',url='https://example.org/private')
        response=self.client.post(f'/s/{self.space.pk}/collecter/')
        self.assertRedirects(response,f'/s/{self.space.pk}/taches/')
        job=Job.objects.get(kind='collect',space=self.space,object_id=0)
        run_job(job.pk)
        self.assertEqual({c.args[0] for c in fetch.call_args_list},{self.source.url,source2.url})
        job.refresh_from_db(); self.assertEqual(job.status,'done')
        self.assertFalse(self.space.enabled)  # Manual launch works with the schedule paused.

    def test_manual_watch_multiple_clicks_share_one_collection(self):
        for _ in range(2): self.client.post(f'/s/{self.space.pk}/collecter/')
        self.assertEqual(Job.objects.filter(space=self.space,kind='collect').count(),1)

    def test_manual_watch_does_not_queue_without_active_source(self):
        self.source.enabled=False; self.source.save()
        response=self.client.post(f'/s/{self.space.pk}/collecter/')
        self.assertRedirects(response,f'/s/{self.space.pk}/sources/')
        self.assertFalse(Job.objects.filter(kind='collect').exists())

    def test_concurrent_letters_cannot_reserve_same_article(self):
        first, second = self.make_letter(), self.make_letter()
        self.space.gmail_token = services.encrypt({'refresh_token':'fake'})
        self.space.sender = 'sender@example.org'; self.space.save()
        recipient = Recipient.objects.create(space=self.space, email='test@example.org')
        first.recipients.add(recipient); second.recipients.add(recipient)
        services.prepare_delivery(first.pk)
        with self.assertRaises(ValueError): services.prepare_delivery(second.pk)
        self.article.refresh_from_db(); self.assertEqual(self.article.reserved_by_id, first.pk)

    @patch('veille.services.requests.post', side_effect=requests.Timeout)
    @patch('veille.services.send_message', return_value=('access','encoded'))
    def test_uncertain_send_is_not_retried(self, message, post):
        letter = self.make_letter(); letter.status='sending'; letter.save()
        self.article.reserved_by=letter; self.article.save()
        with self.assertRaises(ValueError): services.deliver(letter)
        letter.refresh_from_db(); self.assertEqual(letter.status, 'uncertain')
        services.deliver(letter)
        self.assertEqual(post.call_count, 1)
        self.article.refresh_from_db(); self.assertEqual(self.article.reserved_by_id, letter.pk)

    @patch('veille.services.send_message', side_effect=ValueError('auth'))
    def test_failure_before_send_releases_reservation(self, message):
        letter = self.make_letter(); letter.status='sending'; letter.save()
        self.article.reserved_by=letter; self.article.save()
        with self.assertRaises(ValueError): services.deliver(letter)
        letter.refresh_from_db(); self.article.refresh_from_db()
        self.assertEqual(letter.status, 'draft'); self.assertIsNone(self.article.reserved_by_id)

    @patch('veille.services.requests.post')
    @patch('veille.services.send_message', return_value=('access','encoded'))
    def test_successful_send_archives_and_blocks(self, message, post):
        letter = self.make_letter(); letter.status='sending'; letter.save()
        self.article.reserved_by=letter; self.article.save()
        post.return_value.status_code=200; post.return_value.json.return_value={'id':'gmail-id'}
        services.deliver(letter)
        letter.refresh_from_db(); self.article.refresh_from_db()
        self.assertEqual(letter.message_id, 'gmail-id'); self.assertEqual(letter.status,'sent')
        self.assertIsNotNone(self.article.distributed_at)

    @patch('veille.services.generate', return_value='Résumé automatique.')
    @patch('veille.services.public_get', side_effect=ValueError('unavailable'))
    def test_summary_fallback_and_manual_protection(self, fetch, generate):
        letter=self.make_letter(); item=letter.items.get()
        services.summarize(item)
        item.refresh_from_db(); self.assertIn('extrait RSS', item.error)
        item.edited=True; item.summary='Mon texte'; item.save()
        services.summarize(item)
        item.refresh_from_db(); self.assertEqual(item.summary,'Mon texte')

    def test_summary_race_does_not_overwrite_manual_edit(self):
        letter=self.make_letter(); item=letter.items.get()
        def manual_edit(*args):
            NewsletterItem.objects.filter(pk=item.pk).update(summary='Texte humain', edited=True, version=2)
            return 'Texte IA'
        with patch('veille.services.public_get', return_value=b'<main>' + b'content '*30 + b'</main>'), patch('veille.services.generate', side_effect=manual_edit):
            services.summarize(item)
        item.refresh_from_db(); self.assertEqual(item.summary,'Texte humain')

    def test_render_escapes_untrusted_html_and_groups_once(self):
        letter=self.make_letter(); letter.intro='<script>alert(1)</script>'; letter.save()
        art=Article.objects.create(space=self.space,title='<img onerror=alert(1)>',url='https://example.org/other')
        NewsletterItem.objects.create(newsletter=letter,article=art,axis=self.axis,summary='<script>bad</script>',position=2)
        html=services.render_newsletter(letter)
        self.assertNotIn('<script>',html); self.assertNotIn('<img onerror',html)
        self.assertEqual(html.count('Pratiques</h2>'),1)

    def test_oauth_state_is_required(self):
        response=self.client.get('/gmail/retour/?code=forged&state=bad')
        self.assertEqual(response.status_code,400)

    def test_schedule_uses_space_timezone(self):
        self.space.cron='0 8 * * *'; self.space.timezone='Europe/Zurich'
        result=services.next_collection(self.space, datetime(2026,11,25,6,0,tzinfo=dt_timezone.utc))
        self.assertEqual(result.hour,8); self.assertEqual(result.utcoffset(),timedelta(hours=1))

    def test_catchup_queues_only_one_collection(self):
        from .tasks import dispatch_due
        self.space.enabled=True; self.space.next_run=timezone.now()-timedelta(days=5); self.space.save()
        dispatch_due.call_local(); dispatch_due.call_local()
        self.assertEqual(Job.objects.filter(space=self.space,kind='collect').count(),1)

    def test_encryption_roundtrip(self):
        token={'refresh_token':'sensitive'}
        encrypted=services.encrypt(token)
        self.assertNotIn('sensitive',encrypted)
        self.assertEqual(services.decrypt(encrypted),token)

    @patch('veille.services.extract_article_text')
    @patch('veille.services.read_feed')
    def test_rss_default_does_not_download_article(self, feed, extract):
        feed.return_value=services.feedparser.parse(FEED)
        services.collect(self.space)
        extract.assert_not_called()

    @patch('veille.services.extract_article_text',return_value='Un texte intégral sur la robotique.')
    @patch('veille.services.read_feed')
    def test_fulltext_matches_body_and_keeps_title_excerpt(self, feed, extract):
        feed.return_value=services.feedparser.parse(FEED)
        self.axis.equation='IA AND outil* AND robotique'; self.axis.full_text=True; self.axis.save()
        services.collect(self.space)
        article=Article.objects.get(url='https://example.org/article',space=self.space)
        self.assertIn(self.axis,article.axes.all())
        self.assertIn('robotique',article.text)
        extract.assert_called_once()

    @patch('veille.services.extract_article_text',return_value='Le corps contient une publicité.')
    @patch('veille.services.read_feed')
    def test_fulltext_not_can_reject_rss_match(self, feed, extract):
        feed.return_value=services.feedparser.parse(FEED)
        self.axis.equation='IA AND NOT publicité'; self.axis.full_text=True; self.axis.save()
        services.collect(self.space)
        self.assertFalse(Article.objects.filter(url='https://example.org/article').exists())

    @patch('veille.services.extract_article_text',side_effect=ValueError('HTTP 403'))
    @patch('veille.services.read_feed')
    def test_inaccessible_fulltext_is_unknown_not_a_false_positive(self, feed, extract):
        feed.return_value=services.feedparser.parse(FEED)
        self.axis.equation='IA AND NOT publicité'; self.axis.full_text=True; self.axis.save()
        services.collect(self.space)
        self.assertFalse(Article.objects.filter(url='https://example.org/article').exists())
        self.source.refresh_from_db(); self.assertIn('non vérifié',self.source.error)
        self.assertIn('403',self.source.error)

    @patch('veille.services.extract_article_text',side_effect=ValueError('HTTP 403'))
    @patch('veille.services.read_feed')
    def test_failed_fulltext_does_not_block_rss_axes(self, feed, extract):
        feed.return_value=services.feedparser.parse(FEED)
        full=Axis.objects.create(space=self.space,name='Intégral',equation='robotique',full_text=True)
        self.source.axes.add(full)
        services.collect(self.space)
        article=Article.objects.get(url='https://example.org/article',space=self.space)
        self.assertIn(self.axis,article.axes.all()); self.assertNotIn(full,article.axes.all())

    @patch('veille.services.extract_article_text',return_value='Le texte parle de robotique.')
    @patch('veille.services.read_feed')
    def test_extraction_shared_across_axes_and_sources(self, feed, extract):
        feed.return_value=services.feedparser.parse(FEED)
        self.axis.full_text=True; self.axis.save()
        other=Axis.objects.create(space=self.space,name='Autre',equation='robotique',full_text=True)
        self.source.axes.add(other)
        source=Source.objects.create(space=self.space,name='Second flux',url='https://example.org/second')
        source.axes.add(other)
        services.collect(self.space)
        extract.assert_called_once()
        article=Article.objects.get(url='https://example.org/article',space=self.space)
        self.assertEqual(article.sources.count(),2)
        self.assertEqual(article.axes.count(),2)

    @patch('veille.services.public_get')
    def test_fulltext_extraction_removes_navigation_and_scripts(self, fetch):
        body='robotique et enseignement ' * 12
        fetch.return_value=('<html><nav>navigation</nav><article><header>entete</header><p>'+body+'</p><script>interdit()</script><footer>pied</footer></article></html>').encode()
        text=services.extract_article_text('https://example.org/a')
        self.assertIn('robotique',text)
        for excluded in ['navigation','entete','interdit','pied']: self.assertNotIn(excluded,text)

    @patch('veille.services.extract_article_text',side_effect=ValueError('HTTP 403'))
    def test_feed_preview_uses_same_unknown_semantics(self, extract):
        self.axis.full_text=True; self.axis.equation='IA AND NOT publicité'
        sample=services.preview_feed(services.feedparser.parse(FEED),[self.axis])
        self.assertIsNone(sample[0]['retained']); self.assertIn('403',sample[0]['warning'])

    @patch('veille.services.extract_article_text',return_value='Texte sur la robotique.')
    def test_reclassify_downloads_missing_text_and_reuses_cache(self, extract):
        self.axis.full_text=True; self.axis.equation='robotique'; self.axis.save()
        services.reclassify(self.axis); services.reclassify(self.axis)
        extract.assert_called_once()
        self.article.refresh_from_db(); self.assertIn('robotique',self.article.text)
        self.assertIn(self.axis,self.article.axes.all())

    @patch('veille.services.extract_article_text',side_effect=ValueError('page indisponible'))
    def test_reclassify_preserves_previous_assignment_on_failure(self, extract):
        self.axis.full_text=True; self.axis.equation='robotique'; self.axis.save()
        result=services.reclassify(self.axis)
        self.assertIn('1 non vérifié',result)
        self.assertIn(self.axis,self.article.axes.all())

    @patch('veille.services.extract_article_text')
    def test_axis_preview_does_not_download_and_reports_missing_cache(self, extract):
        response=self.client.post(f'/s/{self.space.pk}/axes/?edit={self.axis.pk}',{'name':'Test','equation':'robotique','full_text':'on','action':'test'})
        self.assertContains(response,'Non vérifié')
        extract.assert_not_called()

    def test_axis_fulltext_setting_and_background_reclassify(self):
        response=self.client.post(f'/s/{self.space.pk}/axes/?edit={self.axis.pk}',{'name':'Test','equation':'robotique','full_text':'on','action':'reapply'})
        self.assertEqual(response.status_code,302)
        self.axis.refresh_from_db(); self.assertTrue(self.axis.full_text)
        self.assertTrue(Job.objects.filter(space=self.space,kind='reclassify',object_id=self.axis.pk).exists())

    def test_backup_roundtrip_fixture(self):
        import tempfile
        from pathlib import Path
        letter=self.make_letter(); services.prepare_delivery(letter.pk,manual=True)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'backup.zip'
            call_command('backup',str(path),stdout=io.StringIO())
            with zipfile.ZipFile(path) as archive:
                data=json.loads(archive.read('data.json'))
                self.assertTrue(any(row['model']=='veille.newsletter' for row in data))
                self.assertEqual(archive.read('secret.txt').decode(),settings.SECRET_KEY)

    def test_restore_to_clean_installation(self):
        import tempfile, subprocess, sys, os
        from pathlib import Path
        letter=self.make_letter(); services.prepare_delivery(letter.pk,manual=True)
        with tempfile.TemporaryDirectory() as folder:
            archive=Path(folder)/'backup.zip'
            call_command('backup',str(archive),stdout=io.StringIO())
            env={**os.environ,'DATA_DIR':str(Path(folder)/'restored'),'SECRET_KEY':settings.SECRET_KEY}
            env.pop('DB_HOST',None)
            for args in [['migrate','--noinput'], ['restore',str(archive)]]:
                result=subprocess.run([sys.executable,str(settings.BASE_DIR/'manage.py'),*args],env=env,capture_output=True,text=True,timeout=60)
                self.assertEqual(result.returncode,0,result.stderr)
            command="from veille.models import Newsletter, Article; assert Newsletter.objects.filter(status='sent').count()==1; assert Article.objects.filter(distributed_at__isnull=False).count()==1"
            result=subprocess.run([sys.executable,str(settings.BASE_DIR/'manage.py'),'shell','-c',command],env=env,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)


import requests
from datetime import datetime, timezone as dt_timezone
from django.conf import settings
