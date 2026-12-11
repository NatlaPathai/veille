from unittest.mock import patch
from django.contrib.auth.models import User
from django.test import TestCase, Client, override_settings
from django.utils import timezone
from .models import Space, Axis, Source, Article, Selection, Newsletter, NewsletterItem
from . import services


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ArticleTrashTests(TestCase):
    def setUp(self):
        self.user=User.objects.create_user('alice',password='test-password')
        self.colleague=User.objects.create_user('bob',password='test-password')
        self.space=Space.objects.create(name='Watch',enabled=False,auto_keywords=False)
        self.space.members.add(self.user,self.colleague)
        self.article=Article.objects.create(space=self.space,title='Article à retirer',url='https://example.org/a')
        self.delete=f'/s/{self.space.pk}/article/{self.article.pk}/supprimer/'
        self.bulk=f'/s/{self.space.pk}/articles/supprimer/'
        self.restore=f'/s/{self.space.pk}/article/{self.article.pk}/restaurer/'
        self.client.force_login(self.user)

    def letter(self,status='draft'):
        letter=Newsletter.objects.create(space=self.space,status=status)
        NewsletterItem.objects.create(newsletter=letter,article=self.article,summary='Résumé validé.')
        return letter

    def test_confirmation_is_read_only_and_required(self):
        response=self.client.get(self.delete)
        self.assertContains(response,'Confirmer la suppression')
        self.assertIsNone(Article.objects.get(pk=self.article.pk).deleted_at)
        self.assertEqual(self.client.post(self.delete).status_code,400)
        self.assertEqual(self.client.get(self.restore).status_code,405)
        self.assertIsNone(Article.objects.get(pk=self.article.pk).deleted_at)

    def test_single_delete_hides_article_and_clears_team_selections(self):
        for user in [self.user,self.colleague]:Selection.objects.create(user=user,article=self.article)
        self.client.post(self.delete,{'confirm':'yes'})
        self.article.refresh_from_db();self.assertIsNotNone(self.article.deleted_at)
        self.assertFalse(Selection.objects.filter(article=self.article).exists())
        for state in ['available','all','sent']:
            response=self.client.get(f'/s/{self.space.pk}/',{'state':state})
            self.assertNotIn(self.article,list(response.context['page']))
        trash=self.client.get(f'/s/{self.space.pk}/',{'state':'trash'})
        self.assertIn(self.article,list(trash.context['page']))
        self.assertContains(trash,'Restaurer')

    def test_bulk_deletes_only_confirmed_ids_and_preserves_blocked(self):
        self.letter()
        other=Article.objects.create(space=self.space,title='Second',url='https://example.org/b')
        later=Article.objects.create(space=self.space,title='Plus tard',url='https://example.org/c')
        for art in [self.article,other]:Selection.objects.create(user=self.user,article=art)
        preview=self.client.get(self.bulk)
        self.assertEqual(preview.context['deletable_count'],1)
        Selection.objects.create(user=self.user,article=later)
        self.client.post(self.bulk,{'confirm':'yes','articles':[self.article.pk,other.pk]})
        self.article.refresh_from_db();other.refresh_from_db();later.refresh_from_db()
        self.assertIsNone(self.article.deleted_at);self.assertIsNotNone(other.deleted_at);self.assertIsNone(later.deleted_at)
        self.assertEqual(Selection.objects.filter(user=self.user).count(),2)

    def test_drafts_pending_and_uncertain_sends_are_protected(self):
        for status in ['draft','sending','uncertain']:
            with self.subTest(status=status):
                letter=self.letter(status)
                self.client.post(self.delete,{'confirm':'yes'})
                self.article.refresh_from_db();self.assertIsNone(self.article.deleted_at)
                letter.delete()
        self.article.reserved_by=self.letter('sent');self.article.save()
        self.client.post(self.delete,{'confirm':'yes'})
        self.article.refresh_from_db();self.assertIsNone(self.article.deleted_at)

    def test_sent_archive_and_distribution_lock_survive_trash_and_restore(self):
        letter=self.letter()
        services.prepare_delivery(letter.pk,manual=True)
        letter.refresh_from_db();html=letter.archive_html
        self.client.post(self.delete,{'confirm':'yes'})
        self.assertEqual(self.client.get(f'/s/{self.space.pk}/newsletters/{letter.pk}/apercu/').content.decode(),html)
        self.assertTrue(letter.items.filter(article=self.article).exists())
        self.client.post(self.restore)
        self.article.refresh_from_db();self.assertIsNone(self.article.deleted_at);self.assertIsNotNone(self.article.distributed_at)
        self.assertEqual(self.client.post(f'/s/{self.space.pk}/selection/',{'article':self.article.pk,'selected':'1'}).status_code,404)

    @patch('veille.services.queue_job')
    def test_deleted_article_cannot_be_selected_edited_or_added_to_draft(self,queue):
        services.trash_articles(self.space,[self.article.pk])
        Selection.objects.create(user=self.user,article=self.article)  # stale browser/session
        self.assertEqual(self.client.post(f'/s/{self.space.pk}/selection/',{'article':self.article.pk,'selected':'1'}).status_code,404)
        self.assertEqual(self.client.post(f'/s/{self.space.pk}/article/{self.article.pk}/',{'title':'Changed'}).status_code,409)
        self.client.post(f'/s/{self.space.pk}/newsletters/creer/')
        self.assertFalse(Newsletter.objects.exists());queue.assert_not_called()
        self.assertEqual(self.client.get(f'/s/{self.space.pk}/').context['selection_count'],0)

    def test_restore_returns_article_to_available_without_selecting_it(self):
        services.trash_articles(self.space,[self.article.pk])
        self.client.post(self.restore)
        response=self.client.get(f'/s/{self.space.pk}/')
        self.assertIn(self.article,list(response.context['page']))
        self.assertFalse(Selection.objects.exists())

    def test_access_is_scoped_and_mixed_foreign_ids_change_nothing(self):
        private=Space.objects.create(name='Private')
        foreign=Article.objects.create(space=private,title='Secret',url='https://example.org/secret')
        for action in ['supprimer','restaurer']:
            self.assertEqual(self.client.post(f'/s/{self.space.pk}/article/{foreign.pk}/{action}/',{'confirm':'yes'}).status_code,404)
            self.assertEqual(self.client.post(f'/s/{private.pk}/article/{foreign.pk}/{action}/',{'confirm':'yes'}).status_code,404)
        self.assertEqual(self.client.post(self.bulk,{'confirm':'yes','articles':[self.article.pk,foreign.pk]}).status_code,404)
        self.assertFalse(Article.objects.filter(deleted_at__isnull=False).exists())

    def test_post_requires_csrf_and_valid_bulk_ids(self):
        client=Client(enforce_csrf_checks=True);client.force_login(self.user)
        self.assertEqual(client.post(self.delete,{'confirm':'yes'}).status_code,403)
        for ids in [[],['invalid'],['9'*40]]:
            self.assertEqual(self.client.post(self.bulk,{'confirm':'yes','articles':ids}).status_code,400)
        self.assertIsNone(Article.objects.get(pk=self.article.pk).deleted_at)

    @patch('veille.services.read_feed')
    def test_rss_collection_does_not_resurrect_deleted_url(self,read):
        from types import SimpleNamespace
        axis=Axis.objects.create(space=self.space,name='All',equation='')
        source=Source.objects.create(space=self.space,name='RSS',url='https://example.org/feed');source.axes.add(axis)
        read.return_value=SimpleNamespace(entries=[{'link':self.article.url,'title':'New RSS title'}])
        services.trash_articles(self.space,[self.article.pk])
        progress=[];services.collect(self.space,progress=progress.append)
        self.assertEqual(Article.objects.filter(space=self.space).count(),1)
        self.article.refresh_from_db();self.assertIsNotNone(self.article.deleted_at)
        self.assertEqual(progress[-1]['retained'],0);self.assertEqual(progress[-1]['added'],0)
        self.assertEqual(progress[-1]['examined'],1)

    @patch('veille.web_sources.read_web_source')
    def test_web_collection_and_reclassification_leave_trash_unchanged(self,read):
        axis=Axis.objects.create(space=self.space,name='All',equation='')
        source=Source.objects.create(space=self.space,name='Web',url='https://example.org/news',kind='web');source.axes.add(axis)
        self.article.sources.add(source)
        read.return_value=[{'link':self.article.url,'title':'Changed','summary':'Excerpt','_web_text':'Un contenu suffisamment long. '*20}]
        services.trash_articles(self.space,[self.article.pk])
        services.collect(self.space);services.reclassify(axis)
        self.article.refresh_from_db();self.assertIsNotNone(self.article.deleted_at)
        self.assertFalse(self.article.axes.exists())
        self.assertEqual(Article.objects.filter(space=self.space).count(),1)

    def test_delivery_rejects_stale_reference_to_deleted_article(self):
        services.trash_articles(self.space,[self.article.pk])
        letter=self.letter()
        with self.assertRaisesMessage(ValueError,'supprimé'):services.prepare_delivery(letter.pk,manual=True)
        letter.refresh_from_db();self.assertEqual(letter.status,'draft')
        self.article.refresh_from_db();self.assertIsNone(self.article.reserved_by_id)
