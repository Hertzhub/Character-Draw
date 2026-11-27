# -*- coding: utf-8 -*-
import json, os, re
from PIL import Image, ImageOps

BASE = 'D:/WorkBuddy/2026-11-27-13-49-20/.年会走秀节目统计表.ref'
PROJ = 'D:/WorkBuddy/2026-11-27-13-49-20/年会抽签'
IMG = os.path.join(PROJ, 'images')
os.makedirs(IMG, exist_ok=True)
parsed = json.load(open(BASE + '/parsed.json', encoding='utf-8'))
assets = BASE + '/assets'

# 角色总表顺序（排除真机器人），保留人数标记
ROLES = [
    ('亚洲', ['功夫熊猫', '泰国人妖', '老挝传统服饰', '韩国女团*3', '印尼巨蜥', '马来貘']),
    ('北美洲', ['美国牛仔', '自由女神', '美国队长', '墨西哥亡灵*2', '棒球运动员']),
    ('南美洲', ['桑巴舞', '探戈舞*2', '足球先生*2', '牛油果', '仙人掌']),
    ('大洋洲', ['毛利勇士', '草裙舞']),
    ('非洲', ['部落酋长', '非洲鼓手*2', '埃及法老（待定）', '长颈鹿', '狮子']),
    ('欧洲', ['英国卫兵', '西班牙斗牛*2', '蒙娜丽莎', '俄罗斯套娃*3', '俄罗斯芭蕾舞', '斯巴达勇士']),
    ('极地', ['南极企鹅*2', '北极熊', '北极狐']),
    ('太空', ['宇宙飞船', '宇航员']),
]

roles_out = []
idx = 0
for continent, names in ROLES:
    for name in names:
        idx += 1
        pure = re.sub(r'\*\d+', '', name)
        slots = int(re.search(r'\*(\d+)', name).group(1)) if '*' in name else 1
        d = parsed.get(continent, {}).get(pure)
        img_path = None
        if d and d['imgs']:
            src = os.path.join(assets, continent, d['imgs'][0])
            if os.path.exists(src):
                im = Image.open(src).convert('RGB')
                im.thumbnail((900, 900), Image.LANCZOS)
                # 白底居中
                canvas = Image.new('RGB', (900, 900), 'white')
                canvas.paste(im, ((900 - im.width) // 2, (900 - im.height) // 2))
                img_path = f'role_{idx:02d}.jpg'
                canvas.save(os.path.join(IMG, img_path), 'JPEG', quality=86)
        roles_out.append({
            'id': idx,
            'name': pure,
            'rawName': name,
            'continent': continent,
            'slots': slots,
            'image': img_path,
            'source': 'material' if img_path else 'pending',
        })

json.dump(roles_out, open(os.path.join(PROJ, 'roles.json'), 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)
missing = [r['name'] for r in roles_out if not r['image']]
print('total roles:', len(roles_out), '| with image:', len(roles_out) - len(missing))
print('missing:', missing)
print('total slots:', sum(r['slots'] for r in roles_out))
