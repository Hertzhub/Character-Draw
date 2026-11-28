# -*- coding: utf-8 -*-
"""环球走秀·角色分配 —— 单端口服务端，数据落本地 JSON，多人访问同一服务共享数据。

部署到 Python 托管平台（Render / PythonAnywhere 等）时：
  - 平台通过环境变量 PORT 注入端口，程序已监听 0.0.0.0
  - 设置环境变量 ADMIN_PASSWORD 作为汇总页口令（强烈建议修改默认值）
  - 若平台文件系统不持久，数据会在重启后清空；请选带持久磁盘的方案或挂载卷
"""
import json, os, random, threading, uuid, time, hmac, hashlib
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

ROOT = os.path.dirname(os.path.abspath(__file__))
# 数据目录可通过 DATA_DIR 指向持久化磁盘；未设置时放在项目目录
DATA_DIR = os.environ.get('DATA_DIR') or ROOT
os.makedirs(DATA_DIR, exist_ok=True)
DATA = os.path.join(DATA_DIR, 'data.json')
LOCK = threading.Lock()
ROLES = json.load(open(os.path.join(ROOT, 'roles.json'), encoding='utf-8'))
ROLE_BY_ID = {r['id']: r for r in ROLES}

# 汇总页口令优先级：环境变量 > 本地 admin_password.txt > 默认值
# 部署到公网前，请务必通过环境变量或 admin_password.txt 设置自己的口令
ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD')
if not ADMIN_PASSWORD:
    pw_file = os.path.join(ROOT, 'admin_password.txt')
    if os.path.exists(pw_file):
        try:
            with open(pw_file, encoding='utf-8') as f:
                ADMIN_PASSWORD = f.read().strip()
        except Exception:
            ADMIN_PASSWORD = ''
ADMIN_PASSWORD = ADMIN_PASSWORD or 'show2026'
# 口令校验用的会话令牌（进程内有效，重启后需重新输入口令）
SESSION_SECRET = uuid.uuid4().hex
VALID_SESSIONS = set()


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


def make_session():
    token = uuid.uuid4().hex
    VALID_SESSIONS.add(token)
    return token


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _session(self, u):
        """从 query 或 header 取会话令牌"""
        qs = parse_qs(u.query)
        tok = qs.get('session', [None])[0]
        if not tok:
            tok = self.headers.get('X-Session')
        return tok

    def _authed(self, u):
        return self._session(u) in VALID_SESSIONS

    def _deny(self, msg='Forbidden'):
        self.send_response(403)
        body = msg.encode('utf-8')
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
            # 汇总页开放给所有人，页面内用口令验证
            self._file(os.path.join(ROOT, 'admin.html'), 'text/html; charset=utf-8')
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
            if not self._authed(u):
                self._json({'ok': False, 'error': 'unauthorized'}, 401)
                return
            with LOCK:
                d = load_data()
            rows = []
            for s in d['submissions']:
                draw = next((x for x in d['draws'] if x['token'] == s['token']), {})
                role = ROLE_BY_ID.get(draw.get('role_id'), {})
                rows.append({**s, 'role': role.get('name', ''), 'continent': role.get('continent', '')})
            self._json({'ok': True, 'rows': rows, 'drawn': len(d['draws']), 'roles': ROLES})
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

        if p == '/api/auth':
            # 口令验证，成功返回会话令牌
            pwd = str(body.get('password', ''))
            if hmac.compare_digest(pwd, ADMIN_PASSWORD):
                self._json({'ok': True, 'session': make_session()})
            else:
                self._json({'ok': False, 'error': 'wrong_password'})
            return

        if p == '/api/draw':
            with LOCK:
                d = load_data()
                rem = remaining_roles(d)
                if not rem:
                    self._json({'ok': False, 'error': 'no_roles_left'})
                    return
                pool = []
                for r in rem:
                    pool.extend([r['id']] * r['remaining'])
                rid = random.choice(pool)
                token = uuid.uuid4().hex
                d['draws'].append({'token': token, 'role_id': rid, 'ts': time.time()})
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
                    'ts': time.time(),
                })
                save_data(d)
            self._json({'ok': True})

        elif p == '/api/reset':
            if not self._authed(u):
                self._json({'ok': False, 'error': 'unauthorized'}, 401)
                return
            with LOCK:
                save_data({'draws': [], 'submissions': []})
            self._json({'ok': True})

        else:
            self.send_error(404)


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8765))
    srv = ThreadingHTTPServer(('0.0.0.0', port), Handler)
    print(f'抽签服务已启动: http://0.0.0.0:{port}')
    srv.serve_forever()
