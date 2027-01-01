# Copyright (C) 2026 Loveless Gaming
# SPDX-License-Identifier: GPL-3.0-or-later
r"""Nexus Mods: file lists and update checks (public v2 API, no key), key check and download links (v1, the user's own key),
and the download itself.

Rules kept here:
  - every call is one the user started; nothing polls in the background, and nothing of the site is kept on disk
  - a personal key is used only where Nexus allows it (keyed_downloads)
  - the key goes only to https://api.nexusmods.com, in a header, and API calls never follow a redirect. The download server
    gets a separate request without it. Error texts never hold the key or a download address
  - free accounts can only download with the key + expires that nexusmods.com puts in an nxm:// link; premium ones directly
  - on 429 (limit reached) we stop until the next full hour
"""
import hashlib, http.client, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

from . import APP_ID, NEXUS_DOMAIN, NEXUS_GAME_ID, NEXUS_REGISTERED, VERSION

API = 'https://api.nexusmods.com'
FIELDS = 'fileId groupId name version category date sizeInBytes size primary scannedV2'
GONE = ('ARCHIVED', 'OLD_VERSION', 'REMOVED')
SCAN_OK = ('VERIFIED', 'INTERNALLY_VERIFIED', 'MANUALLY_VERIFIED')
MAX_JSON = 20 * 1024 * 1024
KEY_PAGE = 'https://www.nexusmods.com/users/myaccount?tab=api'
GAME_PAGE = 'https://www.nexusmods.com/%s' % NEXUS_DOMAIN
IMAGE_HOST = 'staticdelivery.nexusmods.com'
MAX_IMAGE = 3 * 1024 * 1024
PAGE, MOST = 20, 80                       # mods per page; the most Nexus gives in one answer
SORTS = {'updated': 'updatedAt', 'new': 'createdAt', 'downloads': 'downloads', 'endorsed': 'endorsements', 'name': 'name'}
SEARCH = '''query($f: ModsFilter, $s: [ModsSort!], $c: Int, $o: Int) { mods(filter: $f, sort: $s, count: $c, offset: $o) {
  totalCount nodes { modId name version summary updatedAt createdAt downloads endorsements adultContent thumbnailUrl author
  uploader { name } } } }'''


def keyed_downloads():
    """May this copy use a personal API key? Nexus allows that only for registered programs and for testing: until the program is
    registered, only a copy with nexus-testing.txt beside it does, and a built program also has to be built for testing (see
    tools/testing_build.py). The file alone does nothing in a program that others got. Everything else works without a key."""
    from .install import program_dir
    if NEXUS_REGISTERED:
        return True
    if getattr(sys, 'frozen', False) and not getattr(sys, 'vmm_testing_build', False):
        return False
    return os.path.isfile(os.path.join(program_dir(), 'nexus-testing.txt'))


class NexusError(ValueError):
    pass


class NoAnswer(NexusError):
    """Nexus cannot be asked right now (no connection, down, too busy). It says nothing about the mod or the file."""


class Cancelled(NexusError):
    pass


class BrokeOff(NexusError):
    """The connection failed; what is there already can be continued."""


class NotThatFile(NexusError):
    """A file with the right size, but not the one that was asked for."""


class LinkGone(NexusError):
    """The download address no longer works: a new one is needed."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class _HttpsRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith('https://'):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _api_open(req, timeout=30):
    return urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout)


def _file_open(req, timeout=60):
    return urllib.request.build_opener(_HttpsRedirect).open(req, timeout=timeout)


def mod_page(mod_id, file_id=None, handler=False):
    """The mod's files page; with handler=True the page that offers the 'Mod Manager Download' link for that file."""
    u = 'https://www.nexusmods.com/%s/mods/%d?tab=files' % (NEXUS_DOMAIN, int(mod_id))
    return u + ('&file_id=%d%s' % (int(file_id), '&nmm=1' if handler else '') if file_id else '')


class Client:
    blocked_until = 0                     # shared: a 429 stops every client in this program

    def __init__(self, key=None, api_open=_api_open, file_open=_file_open, clock=time.time):
        self._key, self._api_open, self._file_open, self._clock = key, api_open, file_open, clock

    # ------------------------------------------------------------ plumbing
    def _headers(self):
        return {'User-Agent': '%s/%s' % (APP_ID, VERSION), 'Application-Name': APP_ID, 'Application-Version': VERSION,
                'Accept': 'application/json'}

    def _call(self, path, body=None, keyed=False):
        if self._clock() < Client.blocked_until:
            raise NoAnswer('Nexus\'s request limit was reached. Try again after %s.'
                           % time.strftime('%H:%M', time.localtime(Client.blocked_until)))
        h = self._headers()
        if keyed:
            if not self._key:
                raise NexusError('This needs your Nexus API key: enter it on the Updates page first.')
            h['apikey'] = self._key
        if body is not None:
            h['Content-Type'] = 'application/json'
            body = json.dumps(body).encode()
        try:
            with self._api_open(urllib.request.Request(API + path, data=body, headers=h), timeout=30) as r:
                raw = r.read(MAX_JSON + 1)
        except urllib.error.HTTPError as e:
            raise self._http_error(e) from None
        except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
            raise NoAnswer('Could not reach Nexus (%s).' % type(getattr(e, 'reason', e)).__name__) from None
        if len(raw) > MAX_JSON:
            raise NexusError('Nexus sent an unexpectedly large answer.')
        try:
            return json.loads(raw)
        except ValueError:
            raise NoAnswer('Nexus sent an answer this version cannot read.') from None      # also the sign-in page of a hotel network

    def _http_error(self, e):
        msg = ''
        try:
            d = json.loads(e.read(20000))
            msg = str(d.get('message') or d.get('error') or '')[:300]
        except Exception:                                     # noqa: BLE001
            pass
        if self._key:
            msg = msg.replace(self._key, '(key)')
        if e.code == 429:
            now = self._clock()
            Client.blocked_until = now - now % 3600 + 3600
            return NoAnswer('Nexus\'s request limit was reached. Try again after the full hour.')
        if e.code == 401:
            return NexusError('Nexus did not accept the API key%s' % (': ' + msg if msg else '.'))
        return (NoAnswer if e.code in (403, 408) or e.code >= 500 else NexusError)('Nexus answered %d%s' % (e.code, ': ' + msg if msg else '.'))

    def _graphql(self, query, variables=None):
        d = self._call('/v2/graphql', dict({'query': query}, **({'variables': variables} if variables else {})))
        return d.get('data'), d.get('errors') or []

    # ------------------------------------------------------------ public reads (no key)
    def mods(self, mod_ids):
        """-> {mod id: {'name', 'files': [file]} or None if the page is gone}, in one call (a second one if a page is gone)."""
        ids, out = sorted({int(i) for i in mod_ids}), {}
        while ids:
            q = ' '.join('i%d: mod(modId: %d, gameId: %d){ name } m%d: modFiles(modId: %d, gameId: %d){ %s }'
                         % (i, i, NEXUS_GAME_ID, i, i, NEXUS_GAME_ID, FIELDS) for i in ids)
            data, errs = self._graphql('{ %s }' % q)
            gone = {int(str(e['path'][0])[1:]) for e in errs if e.get('path') and (e.get('extensions') or {}).get('code') == 'NOT_FOUND'
                    and re.match(r'^[im]\d+$', str(e['path'][0]))} & set(ids)
            if gone:                                          # one missing page empties the whole answer: ask again without it
                out.update(dict.fromkeys(gone))
                ids = [i for i in ids if i not in gone]
                continue
            if errs or not data:
                raise NoAnswer('Nexus could not answer: %s' % str((errs or [{}])[0].get('message', 'no data'))[:200])
            for i in ids:
                out[i] = {'name': (data.get('i%d' % i) or {}).get('name') or 'Mod %d' % i,
                          'files': sorted((_file(i, f) for f in data.get('m%d' % i) or []), key=lambda f: f['file_id'])}
            break
        return out

    def search(self, text='', sort='updated', offset=0, adult=False, count=PAGE):
        """One page of VEIN mods. -> {'total', 'mods': [{mod_id, name, version, summary, author, updated, downloads, ...}]}"""
        f = {'op': 'AND', 'gameId': [{'value': str(NEXUS_GAME_ID), 'op': 'EQUALS'}]}
        if not adult:
            f['adultContent'] = [{'value': False, 'op': 'EQUALS'}]
        words = re.sub(r'[*?\\\s]+', ' ', text).strip()[:80]
        if words:                                             # the name holds the text, or the description its words
            f['filter'] = [{'op': 'OR', 'name': [{'value': words, 'op': 'WILDCARD'}], 'description': [{'value': words, 'op': 'MATCHES'}]}]
        order = [{SORTS[sort]: {'direction': 'ASC' if sort == 'name' else 'DESC'}}]
        d, errs = self._graphql(SEARCH, {'f': f, 's': order, 'c': count, 'o': int(offset)})
        if errs or not (d or {}).get('mods'):
            raise NexusError('Nexus could not search: %s' % str((errs or [{}])[0].get('message', 'no data'))[:200])
        return {'total': int(d['mods'].get('totalCount') or 0), 'mods': [_hit(n) for n in d['mods'].get('nodes') or []]}

    def details(self, mod_id):
        """A mod's page: {'mod_id', 'name', 'text', 'files' (newest first, no retired ones), 'all_files', 'needs'}"""
        i = int(mod_id)
        d, errs = self._graphql('''{ mod(modId: %d, gameId: %d) { name description status modRequirements { nexusRequirements { nodes {
            modId modName notes url externalRequirement gameId } } } } modFiles(modId: %d, gameId: %d) { %s } }'''
                                % (i, NEXUS_GAME_ID, i, NEXUS_GAME_ID, FIELDS))
        if errs or not (d or {}).get('mod'):
            raise NexusError('Nexus does not show this mod any more.')
        m = d['mod']
        files = sorted((_file(i, f) for f in d.get('modFiles') or []), key=lambda f: f['file_id'])
        live = sorted((f for f in files if f['category'] not in GONE), key=lambda f: (f['category'] != 'MAIN', -f['file_id']))
        need = (((m.get('modRequirements') or {}).get('nexusRequirements') or {}).get('nodes')) or []
        return {'mod_id': i, 'name': m.get('name') or 'Mod %d' % i, 'text': plain(m.get('description')), 'files': live, 'all_files': files,
                'needs': [{'name': str(n.get('modName') or n.get('url') or '?'), 'notes': plain(n.get('notes')),
                           'mod_id': int(n['modId']) if str(n.get('modId') or '').isdigit() and not n.get('externalRequirement')
                           and str(n.get('gameId')) == str(NEXUS_GAME_ID) else None} for n in need]}

    def image(self, url):
        """A mod's thumbnail as bytes, or None. Only from Nexus's own picture server, and never with the key."""
        u = urllib.parse.urlsplit(url or '')
        if u.scheme != 'https' or u.hostname != IMAGE_HOST:
            return None
        try:
            with self._file_open(urllib.request.Request(url, headers={'User-Agent': '%s/%s' % (APP_ID, VERSION)}), timeout=15) as r:
                b = r.read(MAX_IMAGE + 1)
            return b if len(b) <= MAX_IMAGE else None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            return None

    def file(self, mod_id, file_id):
        m = self.mods([mod_id])[int(mod_id)]
        f = next((x for x in (m or {}).get('files', []) if x['file_id'] == int(file_id)), None)
        if not f:
            raise NexusError('Nexus has no file %s on mod %s any more.' % (file_id, mod_id))
        return dict(f, mod_name=m['name'])

    def by_md5(self, md5):
        """-> [(mod id, file id)] of VEIN files with exactly this content."""
        if not re.fullmatch(r'[0-9a-f]{32}', md5):
            raise ValueError('not an md5')
        d, errs = self._graphql('{ fileHashes(md5s: ["%s"]){ gameId modFileId modFile { modId } } }' % md5)
        if errs or d is None:
            raise NoAnswer('Nexus could not look the file up.')
        return [(int(h['modFile']['modId']), int(h['modFileId'])) for h in d.get('fileHashes') or []
                if str(h.get('gameId')) == str(NEXUS_GAME_ID) and h.get('modFile')]

    # ------------------------------------------------------------ with the user's key
    def validate(self):
        """-> {'name', 'premium'} (the answer also repeats the key and email: neither is kept)."""
        d = self._call('/v1/users/validate.json', keyed=True)
        return {'name': str(d.get('name') or '?'), 'premium': bool(d.get('is_premium'))}

    def download_url(self, mod_id, file_id, key=None, expires=None):
        p = '/v1/games/%s/mods/%d/files/%d/download_link.json' % (NEXUS_DOMAIN, int(mod_id), int(file_id))
        if key and expires:
            if str(expires).isdigit() and int(expires) < self._clock():
                raise NexusError('That Nexus link has expired. Click "Mod Manager Download" on the page again.')
            p += '?' + urllib.parse.urlencode({'key': key, 'expires': expires})
        d = self._call(p, keyed=True)
        uri = d[0].get('URI') if isinstance(d, list) and d and isinstance(d[0], dict) else None
        if not uri or urllib.parse.urlsplit(uri).scheme != 'https':
            raise NexusError('Nexus gave no usable download address.')
        return urllib.parse.quote(uri, safe='%:/?&=+,;@~!$\'()*')

    def download(self, url, folder, info, progress=None, resume=False, tag=None):
        """Fetch to a .part file, check it, name it after the file. progress(done, total) returning False stops.
        resume=True: a stop or a broken connection keeps the .part file, and the next call goes on from its end. tag: a dict that keeps
        the server's mark for this file between calls. Parts that were joined without that mark only count if Nexus knows the result.
        -> {'path', 'md5', 'confirmed'}; confirmed = Nexus knows exactly these bytes as this file."""
        os.makedirs(folder, exist_ok=True)
        part = part_path(folder, info)
        want, kb = info.get('bytes'), info.get('kb') or 0
        limit = want or (kb + 2) * 1024
        tag, keep = tag if tag is not None else {}, False
        md5, done = hashlib.md5(usedforsecurity=False), 0
        if resume and os.path.isfile(part):
            with open(part, 'rb') as fh:                      # what is there already counts towards the fingerprint
                while b := fh.read(1 << 20):
                    md5.update(b)
                    done += len(b)
        if done > limit:
            md5, done = hashlib.md5(usedforsecurity=False), 0
        if not done:
            tag.clear()
        elif 'joined' not in tag:
            tag['joined'] = True                              # its past is unknown: be strict at the end
        try:
            if not (want and done == want):
                h = {'User-Agent': '%s/%s' % (APP_ID, VERSION)}                                         # no key here
                if done:
                    h['Range'] = 'bytes=%d-' % done
                    if tag.get('etag'):
                        h['If-Range'] = tag['etag']
                with self._file_open(urllib.request.Request(url, headers=h), timeout=30) as r:
                    if done and not _goes_on(r, done, want):  # the server sends the whole file: start over
                        md5, done = hashlib.md5(usedforsecurity=False), 0
                    e = _header(r, 'ETag')
                    e = e if e and not e.startswith('W/') else None
                    tag['joined'] = bool(done and (tag.get('joined') or not e or e != tag.get('etag')))
                    tag['etag'] = e
                    with open(part, 'ab' if done else 'wb') as fh:
                        while True:
                            b = r.read(262144)
                            if not b:
                                break
                            done += len(b)
                            if done > limit:
                                raise NexusError('The download is bigger than Nexus says it should be: thrown away.')
                            fh.write(b)
                            md5.update(b)
                            if progress and progress(done, limit) is False:
                                keep = True
                                raise Cancelled('Download stopped.')
            if (want and done != want) or (not want and done < (kb - 2) * 1024) or not done:
                keep = 0 < done < limit
                raise BrokeOff('The download is incomplete (%d of %d bytes)%s.' % (done, limit, '' if resume else ': thrown away'))
            ext = archive_type(part)
            if not ext:
                raise NexusError('The download is not a .zip, .rar or .7z file: thrown away.')
            keep = True                                       # complete: if only the look-up fails, nothing has to be fetched again
            confirmed = (info['mod_id'], info['file_id']) in self.by_md5(md5.hexdigest())
            if tag.get('joined') and not confirmed:
                keep = False
                raise NexusError('The two halves of this download could not be checked: thrown away. Try again to fetch it in one go.')
            dest = os.path.join(folder, archive_name(info) + ext)
            os.replace(part, dest)
            return {'path': dest, 'md5': md5.hexdigest(), 'confirmed': confirmed}
        except urllib.error.HTTPError as e:
            keep = e.code != 416                              # 416: our part does not fit the file on the server
            raise (LinkGone if e.code in (401, 403, 404, 410) else BrokeOff)('The download server answered %d.' % e.code) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as e:
            keep = True
            raise BrokeOff('The download broke off (%s).' % type(getattr(e, 'reason', e)).__name__) from None
        finally:
            if os.path.exists(part) and not (resume and keep):
                os.remove(part)


def part_path(folder, info):
    return os.path.join(folder, 'nexus-%d-%d.part' % (int(info['mod_id']), int(info['file_id'])))


def _header(r, name):
    return (getattr(r, 'headers', None) or {}).get(name)


def _goes_on(r, start, want):
    """Does this answer continue at byte 'start' of a file of the right size?"""
    m = re.match(r'bytes (\d+)-\d+/(\d+|\*)', _header(r, 'Content-Range') or '')
    return bool(getattr(r, 'status', None) == 206 and m and int(m.group(1)) == start and (not want or m.group(2) in ('*', str(want))))


# ------------------------------------------------------------------ page texts
def plain(text):
    """A Nexus description (BBCode mixed with HTML) as plain text."""
    import html
    t = re.sub(r'\r?\n', '\n', str(text or ''))
    t = re.sub(r'(?is)\[(img|youtube|video)[^\]]*\].*?\[/\1\]', '', t)
    t = re.sub(r'(?i)<br\s*/?>\n?|</p>|\[/?(?:list|center|line|quote|spoiler|code)[^\]]*\]', '\n', t)
    t = re.sub(r'(?i)\[\*\]|<li>', '\n  - ', t)
    t = re.sub(r'(?i)\[/?(?:b|i|u|s|url|size|color|font|left|right|heading|email|sub|sup|table|tr|td|th|h\d)(?:=[^\]]*)?\]', '', t)
    t = html.unescape(re.sub(r'<[^<>]{1,2000}>', '', t))
    return re.sub(r'\n(?:[ \t]*\n)+', '\n\n', re.sub(r'[ \t]+\n', '\n', t)).strip()


def _hit(n):
    return {'mod_id': int(n['modId']), 'name': n.get('name') or '?', 'version': str(n.get('version') or ''), 'summary': plain(n.get('summary')),
            'author': n.get('author') or (n.get('uploader') or {}).get('name') or '?', 'updated': str(n.get('updatedAt') or '')[:10],
            'created': str(n.get('createdAt') or '')[:10], 'downloads': int(n.get('downloads') or 0),
            'endorsed': int(n.get('endorsements') or 0), 'adult': bool(n.get('adultContent')), 'thumb': n.get('thumbnailUrl') or ''}


# ------------------------------------------------------------------ files
def _file(mod_id, f):
    size = int(f.get('sizeInBytes') or 0)                    # often 0 or missing on older files; 'size' is in KB
    return {'mod_id': int(mod_id), 'file_id': int(f['fileId']), 'group': f.get('groupId'), 'name': f.get('name') or '?',
            'version': str(f.get('version') or '?'), 'category': f.get('category') or '', 'date': int(f.get('date') or 0),
            'bytes': size or None, 'kb': int(f.get('size') or 0), 'primary': bool(f.get('primary')), 'scan': f.get('scannedV2')}


def archive_type(path):
    with open(path, 'rb') as fh:
        head = fh.read(8)
    return ('.zip' if head.startswith(b'PK\x03\x04') else '.rar' if head.startswith(b'Rar!\x1a\x07')
            else '.7z' if head.startswith(b'7z\xbc\xaf\x27\x1c') else None)


def archive_name(info):
    name = re.sub(r'[^\w .()+-]+', '_', info['name'])[:80].strip(' .') or 'file'
    return '%s [nexus %d-%d]' % (name, info['mod_id'], info['file_id'])


def version_label(info):
    """Library version: Nexus version texts repeat and restart, so the file id makes it unique."""
    v = re.sub(r'[^\w.+-]+', '-', info['version']).strip('-.')[:30] or '0'
    return '%s-f%d' % (v, info['file_id'])


STAMP = re.compile(r'(\d{4})-(\d\d)-(\d\d)T(\d\d)-(\d\d)Z')


def identify(files, record=None, archive=None):
    """Which Nexus file a library version came from. By its recorded file id, else by the upload time in the archive's name,
    else by its exact size if only one file has it. -> file or None"""
    record = record or {}
    fid = ((record.get('source') or {}).get('nexus') or {}).get('file_id')
    if fid:
        return next((f for f in files if f['file_id'] == fid), None)
    m = STAMP.search(record.get('archive') or archive or '')
    if m:
        import calendar
        t = calendar.timegm(tuple(int(x) for x in m.groups()) + (0, 0, 0, 0))
        hit = [f for f in files if t <= f['date'] < t + 60]
        if len(hit) == 1:
            return hit[0]
    hit = [f for f in files if record.get('size') and f['bytes'] == record['size']]
    return hit[0] if len(hit) == 1 else None


def newer_file(files, have):
    """The file that replaces 'have', or None. First the page's own update chain (group); if that chain was retired, the
    newest main file. A different main file next to one that is still current is not an update (stable / experimental)."""
    live = [f for f in files if f['category'] not in GONE and f['file_id'] > have['file_id']]
    chain = [f for f in live if f['group'] == have['group'] and have['group'] is not None]
    if chain:
        return chain[-1]
    if have['category'] in GONE and not any(f['group'] == have['group'] and f['category'] not in GONE for f in files):
        main = [f for f in live if f['category'] == 'MAIN']
        return main[-1] if main else None
    return None
