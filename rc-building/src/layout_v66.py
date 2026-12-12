"""v6.6 部屋定義: v6.1（layout_v61）の 2F 図書室と未割当（2F 南西）を統合（LGS D-50 x2,550 を撤去）。他の表（RC_LINES・PIT_CELLS・OPENINGS・STAIRS・MECH_EQUIP・UNDER_STAIR ほか）は v6.1 と同じ。"""
from layout_v61 import *  # noqa: F401,F403
import layout_v61 as _V

ROOMS = [('図書室', '2F', (100, 100, 5300, 3725), True, 'req') if r[0] == '図書室' else r
         for r in _V.ROOMS if r[0] != '未割当（2F 南西）']
PARTS = [p[:8] + ('図書室 | 廊下（西）',) if (p[0], p[1], p[2], p[3]) == ('2F', 'x', 3775, 100) else p
         for p in _V.PARTS if not (p[0] == '2F' and p[1] == 'y' and p[2] == 2550)]
WINDOWS = [w[:6] + ('避難用開閉窓（図書室の東寄り、AW-12、内開き・有効 W1,000×H1,100、避難はしご格納・補助錠）',) if 'AW-12' in w[6] else w
           for w in _V.WINDOWS]
