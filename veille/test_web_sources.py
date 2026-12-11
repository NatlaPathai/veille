from unittest.mock import patch, MagicMock
from types import SimpleNamespace
from django.test import TestCase, SimpleTestCase, override_settings
from django.contrib.auth.models import User
from bs4 import BeautifulSoup
from . import web_sources as web, services
from .models import Source, Axis, Space, Article, WebSnapshot, Newsletter, NewsletterItem
from .forms import SourceForm
from .network import HTTPStatusError

BODY='Un article sur IA et éducation, à lire dans une démarche pédagogique. '*5
def page(text=BODY, title='Un article'):
    return BeautifulSoup(f'<html><head><title>Site</title></head><body><nav>publicité</nav><h1>{title}</h1><article><p>{text}</p></article></body></html>','html.parser')


class DiscoveryTests(SimpleTestCase):
    def test_presets_find_records_not_search_filters(self):
        html=BeautifulSoup('<a href="?q=ai&ff1=filter">Artificial intelligence filter</a><div class="r_t"><a href="?q=ai&id=EJ12345">Research title</a></div>', 'html.parser')
        defaults=web.preset('https://eric.ed.gov/?q=ai')
        self.assertEqual(web.discover(html,'https://eric.ed.gov/?q=ai',defaults['link_selector']),['https://eric.ed.gov/?q=ai&id=EJ12345'])
        self.assertEqual(web.preset('https://edu.ge.ch/sem/actualites')['link_selector'],'.teaser-title a')
        self.assertEqual(web.preset('https://www.techlearning.com/technology/ai')['content_selector'],'#article-body')

    @patch('veille.network.urllib3.HTTPSConnectionPool')
    @patch('veille.network.socket.getaddrinfo',return_value=[(2,1,6,'',('93.184.216.34',443))])
    def test_robots_checked_before_redirected_page_is_read(self,dns,pool):
        from .network import public_get
        redirect=MagicMock(status=302,headers={'Location':'/private'})
        pool.return_value.request.return_value=redirect
        checked=[]
        def check(url):
            checked.append(url)
            if url.endswith('/private'):raise ValueError('robots.txt')
        with self.assertRaisesMessage(ValueError,'robots.txt'):
            public_get('https://example.org/',check_url=check)
        self.assertEqual(checked,['https://example.org/','https://example.org/private'])
        self.assertEqual(pool.return_value.request.call_count,1)

    def test_discovery_resolves_links_limits_and_deduplicates(self):
        html=BeautifulSoup('<main><h2><a href="/news/a?utm_source=x">Article A</a></h2><h2><a href="/news/a">Duplicate</a></h2><h2><a href="https://other.org/x">External</a></h2><h2><a href="/news/file.pdf">PDF</a></h2><h2><a href="/news/b">Article B</a></h2><h2><a href="/news/c">Article C</a></h2></main>','html.parser')
        self.assertEqual(web.discover(html,'https://example.org/news',prefix='/news/',limit=2),['https://example.org/news/a','https://example.org/news/b'])

    def test_explicit_links_zone_and_navigation_exclusion(self):
        html=BeautifulSoup('<nav><a href="/noise">Navigation with a long title</a></nav><section class="items"><a href="/article">Title</a></section>','html.parser')
        self.assertEqual(web.discover(html,'https://example.org','.items'),['https://example.org/article'])

    def test_missing_content_zone_is_an_error(self):
        with self.assertRaisesMessage(ValueError,'introuvable'): web.article_data(page(),'https://example.org/a','#missing')

    def test_article_extraction_excludes_navigation(self):
        result=web.article_data(page(),'https://example.org/a')
        self.assertNotIn('publicité',result['_web_text']); self.assertEqual(result['title'],'Un article')

    def test_short_or_javascript_only_page_is_unknown(self):
        with self.assertRaisesMessage(ValueError,'JavaScript'): web.article_data(page('Loading…'),'https://example.org/a')

    def test_eric_metadata_and_url_are_stable(self):
        html=page(); meta=html.new_tag('meta',attrs={'name':'citation_title','content':'Research title'});html.head.append(meta)
        data=web.article_data(html,'https://eric.ed.gov/?q=ai&id=EJ12345')
        self.assertEqual(data['title'],'Research title');self.assertEqual(data['link'],'https://eric.ed.gov/?id=EJ12345')

    @patch('veille.web_sources.public_get',return_value=b'User-agent: *\nDisallow: /private')
    def test_robots_exclusion_is_honored(self, fetch):
        with self.assertRaisesMessage(ValueError,'robots.txt'):web.permitted('https://example.org/private/article',{})

    @patch('veille.web_sources.public_get',side_effect=HTTPStatusError(404))
    def test_missing_robots_allows_public_reading(self, fetch):
        web.permitted('https://example.org/a',{})

    @patch('veille.web_sources.public_get',side_effect=HTTPStatusError(503))
    def test_unavailable_robots_is_not_treated_as_permission(self, fetch):
        with self.assertRaises(ValueError):web.permitted('https://example.org/a',{})


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class WebSourceTests(TestCase):
    def setUp(self):
        self.user=User.objects.create_user('test',password='test-password')
        self.space=Space.objects.create(name='Test',enabled=False,auto_keywords=False);self.space.members.add(self.user)
        self.axis=Axis.objects.create(space=self.space,name='Education',equation='IA AND éducation',full_text=True)
        self.source=Source.objects.create(space=self.space,name='Site',url='https://example.org/news',kind='web')
        self.source.axes.add(self.axis)
        self.client.force_login(self.user)

    def entry(self,text=BODY):
        return {'link':'https://example.org/a','title':'Article IA','summary':'Court extrait','_web_text':text,'_published':None}

    @patch('veille.web_sources.read_web_source')
    def test_web_collection_uses_body_and_creates_one_article(self, read):
        read.return_value=[self.entry()]
        services.collect(self.space); services.collect(self.space)
        article=Article.objects.get(space=self.space)
        self.assertEqual(article.axes.get(),self.axis);self.assertEqual(article.text,BODY)
        self.assertEqual(WebSnapshot.objects.count(),1)

    @patch('veille.web_sources.read_web_source')
    def test_web_snapshot_detects_change_not_identical_reads(self, read):
        self.source.kind='page';self.source.save()
        read.return_value=[self.entry()];services.collect(self.space)
        read.return_value=[self.entry(BODY+' Une modification importante.')];services.collect(self.space)
        self.assertEqual(WebSnapshot.objects.count(),2);self.assertEqual(Article.objects.count(),1)
        self.assertEqual(self.client.get(f'/s/{self.space.pk}/sources/{self.source.pk}/historique/').status_code,200)

    @patch('veille.web_sources.read_web_source')
    def test_changes_never_unlock_distributed_article(self, read):
        self.source.kind='page';self.source.save()
        read.return_value=[self.entry()];services.collect(self.space)
        article=Article.objects.get();letter=Newsletter.objects.create(space=self.space)
        NewsletterItem.objects.create(newsletter=letter,article=article,summary='Résumé')
        services.prepare_delivery(letter.pk,manual=True)
        read.return_value=[self.entry(BODY+' Nouveau texte.')];services.collect(self.space)
        article.refresh_from_db();self.assertIsNotNone(article.distributed_at)
        self.assertEqual(Article.objects.count(),1);self.assertEqual(WebSnapshot.objects.count(),2)

    @patch('veille.web_sources.read_web_source')
    def test_preview_has_no_storage_side_effect(self, read):
        read.return_value=[self.entry()]
        sample,count=services.preview_source(self.source,[self.axis])
        self.assertTrue(sample[0]['retained']);self.assertEqual(count,1)
        self.assertFalse(Article.objects.exists());self.assertFalse(WebSnapshot.objects.exists())

    @patch('veille.web_sources.read_web_source')
    def test_failed_page_does_not_false_positive_with_not(self, read):
        self.axis.equation='NOT publicité';self.axis.save()
        read.return_value=[{'link':'https://example.org/a','title':'A','_web_error':'403'}]
        services.collect(self.space)
        self.assertFalse(Article.objects.exists());self.source.refresh_from_db();self.assertIn('403',self.source.error)

    def test_selectors_and_page_limits_are_validated(self):
        form=SourceForm({'name':'Bad','kind':'web','url':'https://example.org','link_selector':'a[','max_pages':99},space=self.space)
        self.assertFalse(form.is_valid());self.assertIn('link_selector',form.errors);self.assertIn('max_pages',form.errors)
        zero=SourceForm({'name':'Zero','kind':'web','url':'https://example.org','max_pages':0},space=self.space)
        self.assertFalse(zero.is_valid());self.assertIn('max_pages',zero.errors)

    def test_history_cannot_cross_spaces(self):
        other=Space.objects.create(name='Other');source=Source.objects.create(space=other,name='Secret',url='https://example.org/secret')
        self.assertEqual(self.client.get(f'/s/{self.space.pk}/sources/{source.pk}/historique/').status_code,404)

    @patch('veille.web_sources.read_web_source')
    def test_mixed_rss_and_web_share_deduplication(self, read):
        import feedparser
        read.return_value=[self.entry()]
        rss=Source.objects.create(space=self.space,name='RSS',url='https://example.org/feed');rss.axes.add(self.axis)
        self.axis.full_text=False;self.axis.equation='IA';self.axis.save()
        feed=feedparser.parse(b'<rss version="2.0"><channel><title>RSS</title><item><title>Article IA</title><link>https://example.org/a</link><description>Education</description></item></channel></rss>')
        with patch('veille.services.read_feed',return_value=feed):services.collect(self.space)
        article=Article.objects.get();self.assertEqual(article.sources.count(),2)
