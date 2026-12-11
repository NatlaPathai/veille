"""Bounded HTML sources: discover articles or follow one page, without a browser."""
import hashlib
import re
from datetime import datetime, timezone as dt_timezone
from urllib.parse import urljoin, urlsplit, parse_qs, urlencode
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
from django.db import transaction

from .network import public_get, canonical_url, HTTPStatusError

USER_AGENT = 'AthenaVeille'


def preset(url):
    host = (urlsplit(url).hostname or '').removeprefix('www.')
    if host == 'edu.ge.ch' and urlsplit(url).path.startswith('/sem/'):
        return {'link_selector': '.teaser-title a', 'content_selector': '.field--name-field-description', 'path_prefix': '/sem/actualites/'}
    if host == 'eric.ed.gov':
        return {'link_selector': '.r_t a', 'content_selector': '#details', 'path_prefix': ''}
    if host == 'techlearning.com':
        return {'link_selector': '.listingResult a', 'content_selector': '#article-body', 'path_prefix': '/technology/ai/'}
    return {}


def permitted(url, cache):
    p = urlsplit(url)
    origin = f'{p.scheme}://{p.netloc}'
    if origin not in cache:
        parser = RobotFileParser()
        try:
            content = public_get(origin + '/robots.txt')
            parser.parse(content.decode('utf-8', errors='replace').splitlines())
        except HTTPStatusError as error:
            if error.status in (404, 410): parser.parse([])
            else: raise ValueError(f'Lecture de robots.txt impossible (HTTP {error.status}).')
        cache[origin] = parser
    if not cache[origin].can_fetch(USER_AGENT, url):
        raise ValueError('Cette page est exclue de la lecture automatisée par robots.txt.')


def document(url, robots):
    raw, final_url = public_get(url, return_url=True, check_url=lambda target: permitted(target, robots))
    return BeautifulSoup(raw, 'html.parser'), final_url


def article_data(soup, url, selector=''):
    from .services import plain
    if selector:
        nodes = soup.select(selector)
        if not nodes:
            raise ValueError('La zone du texte est introuvable : structure modifiée ou page bloquée. Vérifiez le sélecteur CSS ou laissez-le vide.')
        html = ' '.join(str(node) for node in nodes)
    else:
        node = soup.select_one('[itemprop="articleBody"]') or soup.find('article') or soup.find('main') or soup.body
        if node is None: raise ValueError('Aucun contenu HTML lisible sur cette page.')
        html = str(node)
    text = plain(html)
    if len(text) < 120:
        raise ValueError('Texte insuffisant : page vide, bloquée ou chargée par JavaScript. Essayez une zone de texte différente.')
    citation_title = soup.find('meta', attrs={'name': 'citation_title'})
    title_node = soup.find('h1') or soup.find('title')
    title = citation_title.get('content', '')[:600] if citation_title else (plain(str(title_node))[:600] if title_node else urlsplit(url).path)
    # ERIC records have stable identifiers independent of the search that found them.
    if (urlsplit(url).hostname or '').removeprefix('www.') == 'eric.ed.gov':
        record_id = parse_qs(urlsplit(url).query).get('id', [''])[0]
        if re.fullmatch(r'E[JD]\d+', record_id): url = 'https://eric.ed.gov/?' + urlencode({'id': record_id})
    description = soup.find('meta', attrs={'name': 'description'}) or soup.find('meta', attrs={'property': 'og:description'})
    excerpt = (description.get('content', '') if description else '') or text[:600]
    date_node = soup.find('meta', attrs={'property': 'article:published_time'}) or soup.find('time', datetime=True)
    published = None
    if date_node:
        try:
            published = datetime.fromisoformat(date_node.get('content') or date_node.get('datetime'))
            if published.tzinfo is None: published = published.replace(tzinfo=dt_timezone.utc)
        except (ValueError, TypeError): pass
    return {'link': canonical_url(url), 'title': title, 'summary': excerpt[:20000],
            '_web_text': text, '_published': published}


def discover(soup, url, selector='', prefix='', limit=15):
    root = BeautifulSoup(str(soup), 'html.parser')
    for node in root(['nav', 'header', 'footer', 'aside', 'script', 'style']): node.decompose()
    if selector:
        links = root.select(selector)
    else:
        links = root.select('article h1 a[href], article h2 a[href], article h3 a[href], .entry-title a[href]')
        if not links: links = root.select('article a[href]')
        if not links: links = root.select('main h2 a[href], main h3 a[href]')
        if not links:
            main = root.find('main') or root.body or root
            links = [a for a in main.select('a[href]') if len(a.get_text(' ', strip=True)) >= 20]
    host = urlsplit(url).hostname.lower().removeprefix('www.')
    results, seen = [], set()
    for node in links:
        candidates = [node] if node.name == 'a' else node.select('a[href]')
        for anchor in candidates:
            href = anchor.get('href', '').strip()
            if not href or href.startswith('#'): continue
            try: target = canonical_url(urljoin(url, href))
            except ValueError: continue
            parsed = urlsplit(target)
            if parsed.hostname.lower().removeprefix('www.') != host: continue
            if target == canonical_url(url) or target in seen: continue
            if prefix and not parsed.path.startswith(prefix): continue
            if re.search(r'\.(pdf|zip|jpg|jpeg|png|svg|gif|mp4|mp3|xml|json)$', parsed.path, re.I): continue
            seen.add(target)
            results.append(target)
            if len(results) == limit: return results
    return results


def read_web_source(source):
    robots = {}
    soup, final_url = document(source.url, robots)
    defaults = preset(final_url)
    content_selector = source.content_selector or defaults.get('content_selector', '')
    if source.kind == 'page':
        return [article_data(soup, final_url, content_selector)]
    urls = discover(soup, final_url, source.link_selector or defaults.get('link_selector', ''), source.path_prefix or defaults.get('path_prefix', ''), source.max_pages)
    if not urls:
        raise ValueError('Aucun lien d’article détecté. Précisez la zone des liens ou le chemin des articles. Les listes chargées par JavaScript ne sont pas prises en charge.')
    # Fetch pages during the common collection pipeline, retaining the source settings.
    return [{'link': url, 'title': urlsplit(url).path.rsplit('/', 1)[-1], 'summary': '',
             '_web_pending': True, '_selector': content_selector, '_robots': robots} for url in urls]


def complete_entry(entry):
    if not entry.get('_web_pending'): return entry
    soup, url = document(entry['link'], entry['_robots'])
    return article_data(soup, url, entry['_selector'])


def record_snapshot(source, entry):
    """Persist only real content changes; preview never calls this function."""
    from .models import Source, WebSnapshot
    text = entry['_web_text']
    digest = hashlib.sha256(text.encode()).hexdigest()
    with transaction.atomic():
        Source.objects.select_for_update().get(pk=source.pk)
        previous = WebSnapshot.objects.filter(source=source, url=entry['link']).first()
        if previous and previous.digest == digest: return False
        WebSnapshot.objects.create(source=source, url=entry['link'], title=entry['title'], text=text, digest=digest)
    return True
