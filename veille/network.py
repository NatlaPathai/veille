"""Public HTTP only, pinned DNS, bounded size and redirects (feeds/articles)."""
import ipaddress
import socket
import time
from urllib.parse import urlsplit, urljoin, urlunsplit, parse_qsl, urlencode
import urllib3


class HTTPStatusError(ValueError):
    def __init__(self, status):
        self.status = status
        super().__init__(f'La source répond HTTP {status}.')


def canonical_url(url):
    p = urlsplit(url.strip())
    if p.scheme.lower() not in ('http', 'https') or not p.hostname or p.username or p.password:
        raise ValueError('Une adresse HTTP ou HTTPS publique est requise.')
    port = p.port
    host = p.hostname.lower().encode('idna').decode()
    if ':' in host:
        host = '[' + host + ']'
    netloc = host + (f':{port}' if port and (p.scheme, port) not in [('https', 443), ('http', 80)] else '')
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not k.lower().startswith('utm_') and k.lower() not in ('fbclid', 'gclid')]
    return urlunsplit((p.scheme.lower(), netloc, p.path or '/', urlencode(query), ''))


def public_get(url, limit=2_000_000, return_url=False, check_url=None):
    deadline = time.monotonic() + 45
    for _ in range(5):
        url = canonical_url(url)
        p = urlsplit(url)
        port = p.port or (443 if p.scheme == 'https' else 80)
        if port not in (80, 443):
            raise ValueError('Seuls les ports publics 80 et 443 sont autorisés.')
        addresses = {row[4][0] for row in socket.getaddrinfo(p.hostname, port, type=socket.SOCK_STREAM)}
        if not addresses or any(not ipaddress.ip_address(a).is_global for a in addresses):
            raise ValueError('Les adresses privées ou locales ne sont pas autorisées pour une source.')
        if check_url:
            check_url(url)
        ip = sorted(addresses)[0]
        kwargs = {'timeout': urllib3.Timeout(connect=5, read=15), 'maxsize': 1}
        pool = urllib3.HTTPSConnectionPool(ip, port, server_hostname=p.hostname, assert_hostname=p.hostname, **kwargs) if p.scheme == 'https' else urllib3.HTTPConnectionPool(ip, port, **kwargs)
        response = None
        try:
            path = urlunsplit(('', '', p.path or '/', p.query, ''))
            response = pool.request('GET', path, headers={'Host': p.netloc, 'User-Agent': 'AthenaVeille/0.1', 'Accept-Encoding': 'identity'}, redirect=False, retries=False, preload_content=False)
            if response.status in (301, 302, 303, 307, 308):
                url = urljoin(url, response.headers.get('Location', ''))
                continue
            if response.status != 200:
                raise HTTPStatusError(response.status)
            content = bytearray()
            for chunk in response.stream(16384, decode_content=True):
                content.extend(chunk)
                if len(content) > limit or time.monotonic() > deadline:
                    raise ValueError('Réponse trop volumineuse ou trop lente.')
            return (bytes(content), url) if return_url else bytes(content)
        finally:
            if response: response.close()
            pool.close()
    raise ValueError('Trop de redirections.')
