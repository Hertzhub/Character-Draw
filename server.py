# -*- coding: utf-8 -*-
"""年会走秀角色抽签 —— 单端口服务端，数据落本地 JSON，多人访问同一服务共享数据。"""
import json, os, random, threading, uuid, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, 'data.json')
LOCK = threading.Lock()
ROLES = json.load(open(os.path.join(ROOT, 'roles.json'), encoding='utf-8'))
ROLE_BY_ID = {r['id']: r for r in ROLES}


def load_data():
    if not os.path.exists(DATA):
        return {'draws': [], 'submissions': []}
    try:
        with open(DATA, encoding='utf-8') as f:
            d = json.load(f)
        d.setdefault('draws', [])
        d.setdefault('submissions', [])
        return d
    except Exception:
        return {'draws': [], 'submissions': []}


def save_data(d):
    tmp = DATA + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DATA)


def remaining_roles(d):
    taken = {}
    for rec in d['draws']:
        taken[rec['role_id']] = taken.get(rec['role_id'], 0) + 1
    out = []
    for r in ROLES:
        used = taken.get(r['id'], 0)
        if used < r['slots']:
            out.append({**r, 'remaining': r['slots'] - used})
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _is_local(self):
        ip = self.client_address[0] if self.client_address else ''
        return ip in ('127.0.0.1', '::1', 'localhost')

    def _deny(self):
        self.send_response(403)
        body = 'Forbidden: 汇总表仅允许本机访问'.encode('utf-8')
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, ctype):
        try:
            with open(path, 'rb') as f:
                body = f.read()
        except FileNotFoundError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        if p in ('/', '/index.html'):
            self._file(os.path.join(ROOT, 'index.html'), 'text/html; charset=utf-8')
        elif p == '/admin':
            if not self._is_local():
                self._deny(); return
            self._file(os.path.join(ROOT, 'admin.html'), 'text/html; charset=utf-8')
        elif p == '/api/is-local':
            self._json({'local': self._is_local()})
        elif p == '/api/roles':
            self._json({'roles': ROLES})
        elif p == '/api/state':
            with LOCK:
                d = load_data()
                rem = remaining_roles(d)
                my_token = parse_qs(u.query).get('token', [None])[0]
                mine = next((x for x in d['draws'] if x['token'] == my_token), None)
                submitted = any(s['token'] == my_token for s in d['submissions']) if my_token else False
            self._json({
                'totalRoles': len(ROLES),
                'totalSlots': sum(r['slots'] for r in ROLES),
                'remainingSlots': sum(r['remaining'] for r in rem),
                'drawnCount': len(d['draws']),
                'submittedCount': len(d['submissions']),
                'mine': mine,
                'submitted': submitted,
            })
        elif p == '/api/admin':
            if not self._is_local():
                self._deny(); return
            with LOCK:
                d = load_data()
            rows = []
            for s in d['submissions']:
                draw = next((x for x in d['draws'] if x['token'] == s['token']), {})
                role = ROLE_BY_ID.get(draw.get('role_id'), {})
                rows.append({**s, 'role': role.get('name', ''), 'continent': role.get('continent', '')})
            self._json({'rows': rows, 'drawn': len(d['draws']), 'roles': ROLES})
        elif p.startswith('/images/'):
            name = os.path.basename(p)
            if name and '..' not in name:
                self._file(os.path.join(ROOT, 'images', name), 'image/jpeg')
            else:
                self.send_error(404)
        else:
            self.send_error(404)

    def do_POST(self):
        u = urlparse(self.path)
        p = u.path
        length = int(self.headers.get('Content-Length', 0))
        raw = self.rfile.read(length) if length else b'{}'
        try:
            body = json.loads(raw.decode('utf-8'))
        except Exception:
            self._json({'ok': False, 'error': 'invalid json'}, 400)
            return

        if p == '/api/draw':
            with LOCK:
                d = load_data()
                rem = remaining_roles(d)
                if not rem:
                    self._json({'ok': False, 'error': 'no_roles_left'})
                    return
                # 按剩余签数加权随机，保证每个角色slot机会均等
                pool = []
                for r in rem:
                    pool.extend([r['id']] * r['remaining'])
                rid = random.choice(pool)
                token = uuid.uuid4().hex
                d['draws'].append({'token': token, 'role_id': rid, 'ts': __import__('time').time()})
                save_data(d)
            role = ROLE_BY_ID[rid]
            self._json({'ok': True, 'token': token, 'role': role})

        elif p == '/api/submit':
            token = body.get('token')
            with LOCK:
                d = load_data()
                draw = next((x for x in d['draws'] if x['token'] == token), None)
                if not draw:
                    self._json({'ok': False, 'error': 'invalid_token'}, 400)
                    return
                d['submissions'] = [s for s in d['submissions'] if s['token'] != token]
                d['submissions'].append({
                    'token': token,
                    'name': str(body.get('name', '')).strip()[:40],
                    'height': body.get('height'),
                    'weight': body.get('weight'),
                    'note': str(body.get('note', '')).strip()[:500],
                    'ts': __import__('time').time(),
                })
                save_data(d)
            self._json({'ok': True})

        elif p == '/api/reset':
            if not self._is_local():
                self._deny(); return
            with LOCK:
                save_data({'draws': [], 'submissions': []})
            self._json({'ok': True})

        else:
            self.send_error(404)


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8765))
    srv = ThreadingHTTPServer(('0.0.0.0', port), Handler)
    print(f'抽签服务已启动: http://localhost:{port}')
    srv.serve_forever()
