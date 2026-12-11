from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
from django.contrib.auth.models import User
from django.test import TestCase, Client, override_settings
from django.utils import timezone
from .models import Space, Article, Axis, Source, Recipient, Newsletter, NewsletterItem, Selection, Job, WebSnapshot, FeedEntry
from . import services


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class CleanupTests(TestCase):
    def setUp(self):
        self.user=User.objects.create_user('cleanup',password='test-password')
        self.colleague=User.objects.create_user('colleague',password='test-password')
        self.space=Space.objects.create(name='Veille à supprimer',enabled=False,auto_keywords=False)
        self.space.members.add(self.user,self.colleague)
        self.other=Space.objects.create(name='Autre espace',enabled=False,auto_keywords=False)
        self.other.members.add(self.colleague)
        self.article=Article.objects.create(space=self.space,title='Alpha article',url='https://example.org/a',excerpt='Extrait original',text='Texte à effacer')
        self.foreign=Article.objects.create(space=self.other,title='Autre article',url='https://example.org/a')
        self.base=f'/s/{self.space.pk}/'
        self.empty=self.base+'corbeille/vider/'
        self.delete=self.base+'supprimer/'
        self.client.force_login(self.user)

    def selection_token(self):
        return self.client.get(self.base+'articles/supprimer/').context['selection_token']

    def trash_token(self):
        return self.client.get(self.empty).context['token']

    def trash(self, article=None):
        article=article or self.article
        article.deleted_at=timezone.now()-timedelta(seconds=1)
        article.save(update_fields=['deleted_at'])

    def test_select_all_includes_other_pages_and_only_replaces_own_space_selection(self):
        others=Article.objects.bulk_create([Article(space=self.space,title=f'Item {n}',url=f'https://example.org/item/{n}') for n in range(35)])
        Selection.objects.create(user=self.colleague,article=self.article)
        Selection.objects.create(user=self.user,article=self.foreign)
        self.client.post(self.base+'selection/tout/?page=2')
        self.assertEqual(Selection.objects.filter(user=self.user,article__space=self.space).count(),36)
        self.assertTrue(Selection.objects.filter(user=self.user,article=self.foreign).exists())
        self.assertTrue(Selection.objects.filter(user=self.colleague,article=self.article).exists())
        self.assertEqual(self.client.get(self.base).context['selection_count'],36)

    def test_select_all_uses_the_same_filters_as_list_and_includes_sent_for_cleanup(self):
        axis=Axis.objects.create(space=self.space,name='A');source=Source.objects.create(space=self.space,name='S',url='https://example.org/rss')
        self.article.axes.add(axis);self.article.sources.add(source)
        self.article.published=timezone.now();self.article.distributed_at=timezone.now();self.article.save()
        excluded=Article.objects.create(space=self.space,title='Alpha excluded',url='https://example.org/excluded',published=timezone.now())
        Selection.objects.create(user=self.user,article=excluded)
        query=f'?q=Alpha&axis={axis.pk}&source={source.pk}&from={timezone.now():%Y-%m-%d}&to={timezone.now():%Y-%m-%d}&state=sent'
        expected=list(self.client.get(self.base+query).context['page'])
        self.client.post(self.base+'selection/tout/'+query)
        self.assertEqual(list(Article.objects.filter(selection__user=self.user)),expected)
        response=self.client.get(self.base+query)
        self.assertEqual(response.context['selection_count'],1);self.assertEqual(response.context['newsletter_selection_count'],0)
        token=self.selection_token()
        self.client.post(self.base+'articles/supprimer/',{'confirm':'yes','selection_token':token})
        self.article.refresh_from_db();self.assertIsNotNone(self.article.deleted_at)

    def test_select_all_excludes_reserved_deleted_purged_and_other_spaces(self):
        reserved=Article.objects.create(space=self.space,title='Reserved',url='https://example.org/r',reserved_by=Newsletter.objects.create(space=self.space,status='sending'))
        Article.objects.create(space=self.space,title='Trash',url='https://example.org/t',deleted_at=timezone.now())
        Article.objects.create(space=self.space,title='Purged',url='https://example.org/p',deleted_at=timezone.now(),purged_at=timezone.now())
        self.client.post(self.base+'selection/tout/?state=all')
        self.assertEqual(list(Selection.objects.filter(user=self.user).values_list('article_id',flat=True)),[self.article.pk])
        self.assertEqual(self.client.post(self.base+'selection/tout/?state=trash').status_code,400)

    def test_large_selection_uses_signed_snapshot_instead_of_thousands_of_form_fields(self):
        Article.objects.bulk_create([Article(space=self.space,title=f'Bulk {n}',url=f'https://example.org/bulk/{n}') for n in range(1005)],batch_size=200)
        self.client.post(self.base+'selection/tout/')
        preview=self.client.get(self.base+'articles/supprimer/')
        self.assertEqual(preview.context['total_count'],1006)
        self.assertEqual(len(preview.context['rows']),50)
        token=preview.context['selection_token']
        later=Article.objects.create(space=self.space,title='Later',url='https://example.org/later')
        Selection.objects.create(user=self.user,article=later)
        response=self.client.post(self.base+'articles/supprimer/',{'confirm':'yes','selection_token':token})
        self.assertEqual(response.status_code,302)
        self.assertEqual(Article.objects.filter(space=self.space,deleted_at__isnull=False).count(),1006)
        later.refresh_from_db();self.assertIsNone(later.deleted_at)

    def test_selection_snapshot_cannot_be_tampered_with_or_replayed_by_another_user(self):
        Selection.objects.create(user=self.user,article=self.article);token=self.selection_token()
        self.assertEqual(self.client.post(self.base+'articles/supprimer/',{'confirm':'yes','selection_token':token+'tampered'}).status_code,400)
        self.client.force_login(self.colleague)
        self.assertEqual(self.client.post(self.base+'articles/supprimer/',{'confirm':'yes','selection_token':token}).status_code,400)
        self.assertIsNone(Article.objects.get(pk=self.article.pk).deleted_at)

    def test_empty_trash_requires_valid_confirmation_and_get_does_not_write(self):
        self.trash();token=self.trash_token()
        self.assertIsNone(Article.objects.get(pk=self.article.pk).purged_at)
        self.assertEqual(self.client.post(self.empty,{'token':token}).status_code,400)
        self.assertEqual(self.client.post(self.empty,{'confirm':'yes','token':'bad'}).status_code,400)
        self.assertIsNone(Article.objects.get(pk=self.article.pk).purged_at)

    def test_empty_trash_removes_content_links_and_histories_but_keeps_exclusion(self):
        axis=Axis.objects.create(space=self.space,name='A');source=Source.objects.create(space=self.space,name='S',url='https://example.org/rss')
        self.article.axes.add(axis);self.article.sources.add(source)
        WebSnapshot.objects.create(source=source,url=self.article.url,title='Old',digest='a'*64,text='Historical text')
        foreign_source=Source.objects.create(space=self.other,name='Foreign',url='https://example.org/rss')
        WebSnapshot.objects.create(source=foreign_source,url=self.article.url,title='Keep',digest='b'*64,text='Keep')
        self.trash();self.client.post(self.empty,{'confirm':'yes','token':self.trash_token()})
        self.article.refresh_from_db()
        self.assertIsNotNone(self.article.purged_at);self.assertEqual(self.article.text,'');self.assertEqual(self.article.excerpt,'')
        self.assertFalse(self.article.axes.exists());self.assertFalse(self.article.sources.exists())
        self.assertFalse(WebSnapshot.objects.filter(source=source).exists())
        self.assertTrue(WebSnapshot.objects.filter(source=foreign_source).exists())
        self.assertEqual(self.client.get(self.base+'article/'+str(self.article.pk)+'/').status_code,404)
        self.assertEqual(self.client.post(self.base+'article/'+str(self.article.pk)+'/restaurer/').status_code,404)
        self.assertEqual(self.client.get(self.base+'?state=trash').context['trash_count'],0)

    def test_empty_trash_preserves_sent_archive_and_distribution_status(self):
        letter=Newsletter.objects.create(space=self.space)
        NewsletterItem.objects.create(newsletter=letter,article=self.article,summary='Résumé archivé')
        services.prepare_delivery(letter.pk,manual=True);letter.refresh_from_db();html=letter.archive_html
        self.trash();self.client.post(self.empty,{'confirm':'yes','token':self.trash_token()})
        self.assertEqual(self.client.get(self.base+f'newsletters/{letter.pk}/apercu/').content.decode(),html)
        self.article.refresh_from_db();self.assertIsNotNone(self.article.distributed_at)
        self.assertIsNotNone(self.article.purged_at)

    def test_empty_trash_does_not_include_articles_deleted_after_confirmation_preview(self):
        self.trash();token=self.trash_token()
        later=Article.objects.create(space=self.space,title='Later trash',url='https://example.org/later-trash',deleted_at=timezone.now()+timedelta(seconds=1))
        self.client.post(self.empty,{'confirm':'yes','token':token})
        self.assertIsNotNone(Article.objects.get(pk=self.article.pk).purged_at)
        later.refresh_from_db();self.assertIsNone(later.purged_at)

    def test_empty_trash_rechecks_protected_articles_and_running_jobs(self):
        self.trash();token=self.trash_token()
        job=Job.objects.create(space=self.space,kind='collect',status='running',object_id=0)
        response=self.client.post(self.empty,{'confirm':'yes','token':token},follow=True)
        self.assertContains(response,'Un traitement est en cours')
        self.assertIsNone(Article.objects.get(pk=self.article.pk).purged_at)
        job.delete()
        letter=Newsletter.objects.create(space=self.space)
        NewsletterItem.objects.create(newsletter=letter,article=self.article)
        self.client.post(self.empty,{'confirm':'yes','token':token})
        self.assertIsNone(Article.objects.get(pk=self.article.pk).purged_at)

    @patch('veille.services.read_feed')
    @patch('veille.web_sources.read_web_source')
    def test_purged_rss_and_web_articles_never_return_or_recreate_histories(self,read_web,read_rss):
        axis=Axis.objects.create(space=self.space,name='All')
        rss=Source.objects.create(space=self.space,name='RSS',url='https://example.org/rss');rss.axes.add(axis)
        web=Source.objects.create(space=self.space,name='Web',url='https://example.org/news',kind='web');web.axes.add(axis)
        read_rss.return_value=SimpleNamespace(entries=[{'link':self.article.url,'title':'RSS title'}])
        read_web.return_value=[{'link':self.article.url,'title':'Web title','_web_text':'Un texte de page. '*20}]
        self.trash();services.empty_trash(self.space,timezone.now())
        events=[];services.collect(self.space,progress=events.append)
        self.assertEqual(events[-1]['retained'],0);self.assertEqual(events[-1]['added'],0)
        self.assertFalse(WebSnapshot.objects.filter(source__space=self.space).exists())
        self.assertEqual(Article.objects.filter(space=self.space).count(),1)

    def test_empty_trash_tokens_are_user_space_and_purpose_scoped(self):
        self.trash();token=self.trash_token()
        self.client.force_login(self.colleague)
        self.assertEqual(self.client.post(self.empty,{'confirm':'yes','token':token}).status_code,400)
        self.assertEqual(self.client.post(f'/s/{self.other.pk}/corbeille/vider/',{'confirm':'yes','token':token}).status_code,400)
        self.assertIsNone(Article.objects.get(pk=self.article.pk).purged_at)

    def test_space_delete_confirmation_get_and_wrong_name_preserve_everything(self):
        response=self.client.get(self.delete)
        self.assertContains(response,'Supprimer définitivement cet espace')
        self.assertTrue(Space.objects.filter(pk=self.space.pk).exists())
        self.assertEqual(self.client.post(self.delete,{'space_name':self.space.name}).status_code,400)
        response=self.client.post(self.delete,{'confirm':'yes','space_name':'wrong'})
        self.assertContains(response,'nom exact')
        self.assertTrue(Article.objects.filter(pk=self.article.pk).exists())

    def test_space_delete_removes_own_graph_and_pending_jobs_preserves_accounts_and_other_space(self):
        axis=Axis.objects.create(space=self.space,name='A');source=Source.objects.create(space=self.space,name='S',url='https://example.org/rss');source.axes.add(axis)
        self.article.axes.add(axis);self.article.sources.add(source)
        recipient=Recipient.objects.create(space=self.space,email='test@example.org')
        letter=Newsletter.objects.create(space=self.space,status='sent',archive_html='<p>Archive</p>');letter.recipients.add(recipient)
        item=NewsletterItem.objects.create(newsletter=letter,article=self.article)
        queued=Job.objects.create(space=self.space,kind='summary',object_id=item.pk,status='queued')
        Selection.objects.create(user=self.colleague,article=self.article)
        WebSnapshot.objects.create(source=source,url=self.article.url,title='History',digest='a'*64,text='History')
        FeedEntry.objects.create(source=source,article=self.article,guid='c'*64)
        response=self.client.post(self.delete,{'confirm':'yes','space_name':self.space.name})
        self.assertRedirects(response,'/')
        for obj in [self.space,self.article,axis,source,recipient,letter,item,queued]:
            self.assertFalse(type(obj).objects.filter(pk=obj.pk).exists())
        self.assertFalse(WebSnapshot.objects.exists());self.assertFalse(FeedEntry.objects.exists())
        self.assertTrue(Article.objects.filter(pk=self.foreign.pk).exists());self.assertTrue(Space.objects.filter(pk=self.other.pk).exists())
        self.assertEqual(User.objects.count(),2)
        from .tasks import run_job
        with patch('veille.services.summarize') as summarize:
            run_job(queued.pk);summarize.assert_not_called()

    def test_space_delete_blocks_running_work_and_unresolved_sends(self):
        job=Job.objects.create(space=self.space,kind='collect',object_id=0,status='running')
        response=self.client.post(self.delete,{'confirm':'yes','space_name':self.space.name})
        self.assertContains(response,'Un traitement est en cours');job.delete()
        for status in ['sending','uncertain']:
            letter=Newsletter.objects.create(space=self.space,status=status)
            response=self.client.post(self.delete,{'confirm':'yes','space_name':self.space.name})
            self.assertContains(response,'Un envoi est en cours ou à vérifier')
            self.assertTrue(Space.objects.filter(pk=self.space.pk).exists());letter.delete()

    def test_space_delete_refuses_inconsistent_cross_space_reference_without_partial_deletion(self):
        own=Newsletter.objects.create(space=self.space)
        own_item=NewsletterItem.objects.create(newsletter=own,article=self.article)
        foreign=Newsletter.objects.create(space=self.other)
        NewsletterItem.objects.create(newsletter=foreign,article=self.article)
        response=self.client.post(self.delete,{'confirm':'yes','space_name':self.space.name})
        self.assertContains(response,'référencé dans un autre espace')
        self.assertTrue(NewsletterItem.objects.filter(pk=own_item.pk).exists())
        self.assertTrue(Space.objects.filter(pk=self.space.pk).exists())

    def test_cleanup_routes_are_member_only_and_csrf_protected(self):
        for suffix in ['selection/tout/','corbeille/vider/','supprimer/']:
            self.assertEqual(self.client.post(f'/s/{self.other.pk}/'+suffix,{'confirm':'yes'}).status_code,404)
        client=Client(enforce_csrf_checks=True);client.force_login(self.user)
        for suffix in ['selection/tout/','corbeille/vider/','supprimer/']:
            self.assertEqual(client.post(self.base+suffix,{'confirm':'yes'}).status_code,403)
        self.assertEqual(self.client.get(self.base+'selection/tout/').status_code,405)
        self.assertTrue(Space.objects.filter(pk=self.space.pk).exists())
