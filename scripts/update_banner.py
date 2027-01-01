"""Draws the animated banner on my GitHub profile from my live GitHub stats.

The "Update profile banner" workflow runs this every hour:   python3 scripts/update_banner.py
To draw from a saved API response instead:                   python3 scripts/update_banner.py data.json

Each tower is one week of contributions, for the last 14 weeks. Only public repositories are read, and if
GitHub's answer is missing something the script stops, so the last good banner stays up.
It uses only the Python standard library.
"""
import datetime, html, http.client, json, math, os, pathlib, random, re, sys, time, urllib.error, urllib.request
import xml.etree.ElementTree

LOGIN = 'MRFrazer25'
OUT = pathlib.Path(__file__).resolve().parent.parent / 'assets'
QUERY = '''query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      totalPullRequestContributions
      contributionCalendar { totalContributions weeks { contributionDays { contributionCount date } } }
    }
    repositories(first: 100, privacy: PUBLIC, isFork: false, ownerAffiliations: OWNER) {
      nodes { name isPrivate isFork pushedAt latestRelease { tagName publishedAt } }
    }
  }
}'''


# ---------- live data ----------
def fetch():
    """Ask GitHub for the current numbers. Waits and tries again if GitHub is briefly unavailable."""
    url = os.environ.get('GITHUB_GRAPHQL_URL', 'https://api.github.com/graphql')
    request = urllib.request.Request(url, json.dumps({'query': QUERY, 'variables': {'login': LOGIN}}).encode(), {
        'Authorization': 'Bearer ' + os.environ['GITHUB_TOKEN'], 'Content-Type': 'application/json', 'User-Agent': 'profile-banner'})
    for wait in (5, 20, None):
        try:
            with urllib.request.urlopen(request, timeout=30) as reply:
                raw = json.load(reply)
            if raw.get('data') or wait is None:
                return raw
        except (OSError, http.client.HTTPException, json.JSONDecodeError) as problem:
            refused = isinstance(problem, urllib.error.HTTPError) and problem.code < 500 and problem.code != 429
            if refused or wait is None:
                raise
        time.sleep(wait)


def check(raw, today):
    """Stop here if the answer is incomplete or old, so a bad reply never replaces a good banner."""
    # a failed release lookup is fine, Stats handles it
    errors = [e for e in raw.get('errors') or [] if 'latestRelease' not in (e.get('path') or [])]
    if errors or not (raw.get('data') or {}).get('user'):
        sys.exit(f"GitHub returned an error: {raw.get('errors')}")
    user = raw['data']['user']
    calendar = user['contributionsCollection']['contributionCalendar']
    if len(calendar['weeks']) < 14 or not calendar['totalContributions'] or not user['repositories']['nodes']:
        sys.exit('GitHub returned incomplete data')
    newest = max(day['date'] for week in calendar['weeks'] for day in week['contributionDays'])
    if (today - datetime.date.fromisoformat(newest)).days > 2:
        sys.exit(f'GitHub returned old data, newest day is {newest}')


class Stats:
    def __init__(self, raw):
        user = raw['data']['user']
        calendar = user['contributionsCollection']['contributionCalendar']
        days = [d for w in calendar['weeks'] for d in w['contributionDays']]
        self.total = calendar['totalContributions']      # GitHub counts the past 12 months, not the calendar year
        self.active = sum(d['contributionCount'] > 0 for d in days)
        self.pulls = user['contributionsCollection']['totalPullRequestContributions']
        best = max(days, key=lambda d: d['contributionCount'])
        self.best = best['contributionCount']
        self.best_date = short(datetime.date.fromisoformat(best['date'])) if self.best else ''
        run = self.streak = 0
        for d in days:
            run = run + 1 if d['contributionCount'] else 0
            self.streak = max(self.streak, run)
        weeks = [self.week(w['contributionDays']) for w in calendar['weeks']]
        top = max(weeks, key=lambda w: w['sum'])
        self.best_week = top if top['sum'] else None
        self.weeks = weeks[-14:]
        self.top_week = max(1, max(w['sum'] for w in self.weeks))
        # the API is only asked for public repositories, and this skips anything private or forked again
        repos = [r for r in user['repositories']['nodes'] if not r['isPrivate'] and not r['isFork'] and r['name'].lower() != LOGIN.lower()]
        self.repos = len(repos)
        cut = lambda t: t if len(t) <= 34 else t[:33] + '\u2026'
        released = [r for r in repos if r['latestRelease']]
        newest = max(released, key=lambda r: r['latestRelease']['publishedAt'] or '') if released else None
        self.release = cut(f"{newest['name']} {newest['latestRelease']['tagName']}") if newest else ''
        # check() only lets a failed release lookup through. If it was for the project on the sign, keep the sign as it is
        nodes, shown = user['repositories']['nodes'], shown_release()
        failed = [nodes[i]['name'] for e in raw.get('errors') or [] for i in e['path'] if isinstance(i, int)]
        if shown.split(' ')[0] in failed:
            self.release = shown
        self.updated = cut(max(repos, key=lambda r: r['pushedAt'] or '')['name']) if repos else ''

    @staticmethod
    def week(days):
        start = datetime.date.fromisoformat(days[0]['date'])
        start -= datetime.timedelta(days=(start.weekday() + 1) % 7)      # GitHub weeks start on Sunday
        end = start + datetime.timedelta(days=6)
        a, b = short(start), short(end)
        # a week that crosses two months belongs to the month that has at least 4 of its 7 days
        return {'start': a, 'span': f'{a}-{end.day}' if start.month == end.month else f'{a}-{b}',
                'month': (start + datetime.timedelta(days=3)).strftime('%B').upper(), 'sum': sum(d['contributionCount'] for d in days)}


def shown_release():
    """The latest release named on the current banner."""
    banner = OUT / 'midnight-cruise.svg'
    found = re.search(r'LATEST RELEASE</text><text[^>]*>([^<]+)<', banner.read_text(encoding='utf-8')) if banner.exists() else None
    return html.unescape(found[1]) if found else ''


def short(date):
    return date.strftime('%b ').upper() + str(date.day)


# ---------- drawing helpers ----------
FONT = "ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace"
NAVY, INK = '#060b1d', '#03050f'
BLUE, SKY_BLUE, AQUA, ICE = '#2f6dff', '#5aa2ff', '#38d3ff', '#e6fbff'
VIOLET = '#9468ff'          # always marks the best day or week
EM = .62                    # widest monospace letter, as a share of the font size
FREEZE = None               # a time in seconds draws a still picture instead of an animation


def f(v):
    return f'{v:.2f}'.rstrip('0').rstrip('.') if isinstance(v, float) else str(v)


def rect(x, y, w, h, fill, r=0, more=''):
    return f'<rect x="{f(x)}" y="{f(y)}" width="{f(w)}" height="{f(h)}" fill="{fill}"' + (f' rx="{f(r)}"' if r else '') + f' {more}/>'


def circ(x, y, r, fill, more=''):
    return f'<circle cx="{f(x)}" cy="{f(y)}" r="{f(r)}" fill="{fill}" {more}/>'


def path(d, fill='none', more=''):
    return f'<path d="{d}" fill="{fill}" {more}/>'


def text(x, y, s, fill, size, anchor='start', weight=600, more=''):
    return f'<text x="{f(x)}" y="{f(y)}" fill="{fill}" font-size="{f(size)}" font-weight="{weight}" text-anchor="{anchor}" {more}>{html.escape(str(s))}</text>'


def at(x, y, inner):
    return f'<g transform="translate({f(x)} {f(y)})">{inner}</g>'


def grad(i, stops, x2=0, y2=1):
    return f'<linearGradient id="{i}" x1="0" y1="0" x2="{x2}" y2="{y2}">' + ''.join(
        f'<stop offset="{o}" stop-color="{c}"' + (f' stop-opacity="{a}"' if a != 1 else '') + '/>' for o, c, a in stops) + '</linearGradient>'


def glow(i, c, a=.8):
    return f'<radialGradient id="{i}"><stop stop-color="{c}" stop-opacity="{a}"/><stop offset=".45" stop-color="{c}" stop-opacity="{a * .35:.2f}"/><stop offset="1" stop-color="{c}" stop-opacity="0"/></radialGradient>'


def fit(s, size, room):
    """Largest font size up to size that keeps s inside room."""
    return round(min(size, room / (max(1, len(str(s))) * EM)), 1)


def plural(n, word):
    return word if n == 1 else word + 's'


def value_at(keys, dur, t):
    """The value at time t, between two keys."""
    t %= dur
    for a, b in zip(keys, keys[1:]):
        if a[0] <= t <= b[0]:
            u = 0 if b[0] == a[0] else (t - a[0]) / (b[0] - a[0])
            return tuple(p + (q - p) * u for p, q in zip(a[1:], b[1:]))
    return tuple(keys[-1][1:])


def full(keys, dur):
    """Make the key list start at 0, end at dur and never go backwards."""
    keys = sorted(((max(0, min(dur, k[0])),) + tuple(k[1:]) for k in keys), key=lambda k: k[0])
    if keys[0][0] > 0:
        keys = [(0,) + keys[0][1:]] + keys
    if keys[-1][0] < dur:
        keys = keys + [(dur,) + keys[-1][1:]]
    return keys


_anim_id = 0
_keyframes_css = []


def _next_anim(prefix):
    global _anim_id
    _anim_id += 1
    return f'{prefix}{_anim_id}'


def _pct(t, dur):
    return f'{(t / dur * 100):.2f}'.rstrip('0').rstrip('.') + '%'


def move(inner, keys, dur, kind='translate'):
    """Wrap inner in a group whose transform follows keys [(time, value...)].
    Emits CSS @keyframes animation instead of SMIL for broader GitHub mobile support."""
    keys = full(keys, dur)
    if FREEZE is not None:
        return f'<g transform="{kind}({" ".join(f(float(v)) for v in value_at(keys, dur, FREEZE))})">{inner}</g>'
    name = _next_anim('mv')
    frames = []
    for k in keys:
        pct = _pct(k[0], dur)
        if kind == 'translate':
            frames.append(f'{pct}{{transform:translate({f(k[1])}px,{f(k[2])}px)}}')
        elif kind == 'rotate':
            angle = k[1]
            if len(k) > 2 and (k[2] != 0 or k[3] != 0):
                cx, cy = k[2], k[3]
                frames.append(f'{pct}{{transform:translate({f(cx)}px,{f(cy)}px) rotate({f(angle)}deg) translate({f(-cx)}px,{f(-cy)}px)}}')
            else:
                frames.append(f'{pct}{{transform:rotate({f(angle)}deg)}}')
        elif kind == 'scale':
            frames.append(f'{pct}{{transform:scale({f(k[1])})}}')
    body = ''.join(frames)
    _keyframes_css.append(f'@keyframes {name}{{{body}}}')
    first = keys[0]
    if kind == 'translate':
        initial = f'translate({f(first[1])}px,{f(first[2])}px)'
    elif kind == 'rotate':
        initial = f'rotate({f(first[1])}deg)'
    else:
        initial = f'scale({f(first[1])})'
    return f'<g style="transform:{initial};animation:{name} {f(dur)}s linear infinite;transform-origin:0 0">{inner}</g>'


def fade(inner, keys, dur):
    """Like move, for opacity. Emits CSS @keyframes instead of SMIL."""
    keys = full(keys, dur)
    if FREEZE is not None:
        v = value_at(keys, dur, FREEZE)[0]
        return f'<g opacity="{v:.2f}">{inner}</g>' if v > .01 else ''
    name = _next_anim('fd')
    frames = [f'{_pct(k[0], dur)}{{opacity:{f(float(k[1]))}}}' for k in keys]
    body = ''.join(frames)
    _keyframes_css.append(f'@keyframes {name}{{{body}}}')
    return f'<g style="opacity:{f(float(keys[0][1]))};animation:{name} {f(dur)}s linear infinite">{inner}</g>'


# ---------- the car ----------
def driver(x, y, size):
    """A stick figure behind the glass with a hand on the wheel, bottom at y."""
    line = f'stroke="{ICE}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"'
    figure = path('M-5-4L-1-29M-2-23L13-11L30-20', 'none', line) + path('M27-32L36-9', 'none', f'stroke="{SKY_BLUE}" stroke-width="5" stroke-linecap="round"') + circ(2, -44, 13, '#0a1a44', line)
    return f'<g transform="translate({f(x)} {f(y)}) scale({f(size)})">{figure}</g>'


CAR_DEFS = (grad('carpaint', [(0, '#5b95f5', 1), (.2, '#2450ad', 1), (.5, '#0d1c47', 1), (1, '#03050d', 1)]) + grad('carglass', [(0, '#0a1f52', 1), (.55, '#1c5cab', 1), (1, '#3f9be8', 1)], 1, 1)
            + grad('intake', [(0, '#010208', 1), (1, '#10265c', 1)], 1, 0) + glow('under', AQUA, .6) + glow('lampglow', '#9fe9ff', .85) + glow('pool', '#bfefff', .5))


def car_side():
    """Side view of a made-up mid-engine supercar, facing right. Tires touch the road at y = 0. Not based on any real model."""
    line = lambda d, c, w: path(d, 'none', f'stroke="{c}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"')
    shine = 'opacity=".28"'
    return (path('M-94-8L-105-15L-109-29L-106-40L-113-46C-100-46.500-88-47-77-48.500C-58-51-44-57-20-58C-3-58.500 9-55 21-49L40-40.500C47-39.500 53-41.500 64-41.500C82-41.500 98-33 109-21.500L112-15.500L108-8Z', 'url(#carpaint)', f'stroke="{AQUA}" stroke-width="1.700" stroke-linejoin="round"')
            # light on the rear hip and the front fender
            + path('M-104-42.500C-88-45.500-72-46.500-58-45C-46-43.500-36-40-26-36.500C-42-37-60-39.500-78-39C-90-38.500-99-39.500-104-42.500Z', '#a9d4ff', shine)
            + path('M43-37.500C54-39.500 70-39.500 82-35.500C91-32.500 98-28 103-24C91-29.500 75-33.500 61-33.500C53-33.500 47-35 43-37.500Z', '#a9d4ff', shine)
            # glass, driver, pillar, reflection
            + path('M-38-46.500C-31-51.500-24-54.500-15-55C-1-55.500 9-52 20-46.500L35-39.500C16-38-14-39.500-38-46.500Z', 'url(#carglass)', f'stroke="{INK}" stroke-width="1"') + driver(1, -38.4, .25)
            + path('M-17-55L-22-42.500L-18-41.800L-12.500-55Z', '#050b20') + path('M17-48L33-40L28-39.200L13-49.500Z', '#ffffff', 'opacity=".2"')
            # crease, side intake, door, front vent
            + line('M-104-37C-88-41-70-41-56-38C-40-34.500-26-33.500-8-34C20-34.500 48-32 84-27', '#6fb4ff', 1)
            + path('M-9-30.500L-35-33C-39-30-41.500-26-41.500-21L-37-13.500H-25Z', 'url(#intake)', 'stroke="#4f9bff" stroke-width="1" stroke-linejoin="round"') + line('M-38-28L-16-25.500M-40-21.500L-20-20', '#1c3f8a', 1)
            + line('M22-38C25-31 24-22 18-13.500', INK, 1.2) + rect(6, -31, 7, 1.6, ICE, .8) + path('M43-25L32-30C34-24 31-18 26-13.500H41Z', '#010208')
            # sill, mirror, front intake, splitter
            + path('M-42-7.500L-37-13.500H34L45-7.500Z', '#02040c') + line('M-36-12.800H33', BLUE, 1.1) + path('M27-40.500L33-46L39-45.500L38-42.500L31-40Z', '#12265e', f'stroke="{AQUA}" stroke-width=".9"')
            + path('M89-20L108-18L105-10H88Z', '#010208') + line('M91-15L106-14', '#1c3f8a', 1) + path('M86-8L113-8.500L110-5.500H88Z', '#0a1229', f'stroke="{AQUA}" stroke-width=".9" stroke-linejoin="round"')
            # headlight, tail light, diffuser, exhaust
            + path('M82-35C92-32 101-26.500 106-21.500L97-24C91-27 86-30.500 82-35Z', '#ffffff') + path('M-108.500-36L-89-39L-91.500-35.800L-108.500-32.500Z', '#8feaff') + '<ellipse cx="-107" cy="-35" rx="14" ry="10" fill="url(#lampglow)" opacity=".6"/>'
            + path('M-104-15.500L-87-13L-85-7H-95Z', '#010208') + line('M-99-14L-93-7.500M-93-13L-89-7.500', '#1c3f8a', 1) + rect(-105, -24, 8, 4.4, '#02040a', 2.2, 'stroke="#a9c6f2" stroke-width="1"'))


# ---------- the scene ----------
def stars(w, h, n, seed):
    """Random stars, always the same ones for a seed."""
    r = random.Random(seed)
    return ''.join(circ(r.uniform(4, w - 4), r.uniform(4, h), r.choice((.7, .9, 1.3)), '#d5e6ff', f'opacity="{r.uniform(.35, .9):.2f}"') for _ in range(n))


def scene(d, phone):
    """The night drive. Returns the picture, its size and its gradients."""
    W, H = (430, 300) if phone else (860, 290)
    shore, quay, rail, road = 130, 18, H - 74, H - 54
    water = shore + quay
    v, L = 150, 2700
    dur = L / v
    n = len(d.weeks)
    m = 10 if phone else 24
    pitch = (W - 2 * m) / n
    bw = pitch * .74
    best = d.best_week['start'] if d.best_week else None
    tall = 64 if phone else 78

    def tower(i):
        """Height follows the week's total. Roofs are flat, stepped or rounded so the city looks varied."""
        w = d.weeks[i]
        h = 8 + tall * math.sqrt(w['sum'] / d.top_week)
        x, y = m + i * pitch + (pitch - bw) / 2, shore - h
        cols = 3 if phone else 5
        gap = bw / cols
        shape = i % 3 if h > 26 else 0
        g = rect(x, y, bw, h, '#081230', 5 if shape == 2 else 0) + (rect(x, y + 8, bw, h - 8, '#081230') if shape == 2 else '')
        if shape == 1:
            g = rect(x, y + 7, bw, h - 7, '#081230') + rect(x + bw * .2, y, bw * .6, 8, '#081230') + rect(x + bw * .2, y, bw * .6, 1.6, '#4f9bff')
        g += rect(x + (4 if shape == 2 else 0), y + (7 if shape == 1 else 0), bw - (8 if shape == 2 else 0), 1.6, '#4f9bff')
        if not w['sum']:
            return g
        off = 7 if shape == 1 else 0
        rows = max(1, int((h - 6 - off) // 7))
        win = ''.join(f'M{f(x + q * gap + gap * .25)} {f(y + 5.0 + off + k * 7)}h{f(gap * .5)}v3.5h-{f(gap * .5)}z' for k in range(rows) for q in range(cols))
        return g + path(win, VIOLET if w['start'] == best else '#e2f6ff')

    skyline = ''.join(tower(i) for i in range(n))
    # the dark outline keeps a number readable if its tower stands in front of the moon
    numbers = '<g stroke="#071a48" stroke-width="3" paint-order="stroke" stroke-linejoin="round">' + ''.join(text(m + (i + .5) * pitch, shore - 16 - tall * math.sqrt(w['sum'] / d.top_week), w['sum'], VIOLET if w['start'] == best else '#cfe6ff', fit(w['sum'], 14.5 if phone else 13, pitch - 2), 'middle', 700) for i, w in enumerate(d.weeks)) + '</g>'
    mx, my, mr = W * (.66 if phone else .6), 54 if phone else 58, 25 if phone else 34
    moon = (circ(mx, my, mr * 2.3, 'url(#moonglow)') + circ(mx, my, mr, 'url(#moon)')
            + ''.join(circ(mx + a * mr, my + b * mr, q * mr, '#b9d7ff', 'opacity=".5"') for a, b, q in ((-.42, .18, .24), (.32, -.34, .17), (.44, .36, .12), (-.12, -.55, .09), (.05, .55, .13))))
    r = random.Random(3)
    ripples = ''
    for k in range(4):
        dashes = ''.join(rect(r.uniform(0, W), r.uniform(water + 5, rail - 6), r.uniform(12, 46), 1.6, '#bfe6ff', .8, f'opacity="{r.uniform(.18, .5):.2f}"') for _ in range(8 if phone else 15))
        ripples += move(dashes, [(0, -5 + k * 3, 0), (2.2 + k * .5, 5 - k * 3, 0), (4.4 + k, -5 + k * 3, 0)], 4.4 + k)
    trail = ''.join(rect(mx - q / 2, water + 5 + k * 7.5, q, 2.6, '#e6f6ff', 1.3, f'opacity="{.75 - k * .08:.2f}"') for k, q in enumerate((46, 34, 52, 28, 44, 24, 38)) if water + 5 + k * 7.5 < rail - 4)
    # every month is named under its own weeks, oldest on the left, with a line between months
    groups = []
    for i, w in enumerate(d.weeks):
        if groups and groups[-1][0] == w['month']:
            groups[-1][2] += 1
        else:
            groups.append([w['month'], i, 1])
    size = 15 if phone else 13
    full_names = all(len(name) * size * EM <= k * pitch - 10 for name, _, k in groups)
    months = ''
    for name, i, k in groups:
        name = name if full_names else name[:3]
        months += text(m + (i + k / 2) * pitch, shore + 13.5, name, '#d6ecff', fit(name, size, k * pitch - 3), 'middle', 700)
        months += rect(m + i * pitch - .8, shore + 3, 1.6, 12, '#4f9bff') if i else ''

    # roadside: everything here is on the far side of the road, so nothing ever covers the car
    def palm(h, flip):
        leaf = ''.join(path(p, '#02050f') for p in ('M0 0Q-20-20-46-6Q-22-9 0 4Z', 'M0 0Q-14-28-36-30Q-14-19 2 2Z', 'M0 0Q8-30 32-32Q14-18 2 3Z', 'M0 0Q24-18 46-2Q22-7 0 4Z', 'M0 0Q-22-4-34 18Q-14 4 2 3Z', 'M0 0Q22-4 32 18Q14 4 0 3Z'))
        sway = move(f'<g transform="scale(.74)">{leaf}</g>', [(0, -2, 0, 0), (1.6, 3, 0, 0), (3.2, -2, 0, 0)], 3.2, 'rotate')
        return path(f'M-4 0Q{4 * flip} {-h / 2} {6 * flip - 2} {-h}H{6 * flip + 3}Q{4 * flip + 7} {-h / 2} 5 0Z', '#02050f') + at(6 * flip, -h, sway)

    lamp = path('M0 0V-66Q0-78 14-78H24', 'none', 'stroke="#2b5fc4" stroke-width="3"') + circ(25, -74, 17, 'url(#lampglow)') + rect(16, -80, 18, 5, '#5aa2ff', 2.5) + rect(19, -75.5, 12, 2.6, '#ffffff', 1.3)

    def sign(top, body, color):
        size, head = fit(body, 17 if phone else 15, W - 60), 14 if phone else 12
        w = max(len(top) * head * EM, len(body) * size * EM) + 24
        return (rect(-w / 2 + 16, -44, 5, 44, '#1d3f8f') + rect(w / 2 - 21, -44, 5, 44, '#1d3f8f') + rect(-w / 2, -80, w, 40, '#08225e', 7, f'stroke="{ICE}" stroke-width="2"')
                + text(0, -65, top, '#bfeaff', head, 'middle') + text(0, -47 if phone else -48, body, color, size, 'middle', 700))
    signs = [(430, 'LATEST RELEASE', d.release, '#ffffff'), (1330, 'LAST UPDATED', d.updated, '#ffffff')]
    if d.best_week:
        signs.append((2230, 'BEST WEEK', f"{d.best_week['sum']} {plural(d.best_week['sum'], 'contribution')}, {d.best_week['span'].title()}", '#b79bff'))
    lamps = (690, 1080, 1590, 1980, 2480)
    side = [(x, sign(a, b, c)) for x, a, b, c in signs if b] + [(x, palm(h, s)) for x, h, s in ((110, 50, 1), (900, 46, -1), (1790, 52, 1), (2620, 44, -1))] + [(x, lamp) for x in lamps]
    copies = lambda things, y: ''.join(at(x + o, y, g) for o in (-L, 0, L) for x, g in things if -220 < x + o < L + W + 220)
    scroll = lambda g: move(g, [(0, 0, 0), (dur, -L, 0)], dur)
    posts = ''.join(rect(x, rail - 1, 4, 14, '#1d3f8f') for x in range(0, L + W + 60, 60))
    pools = copies([(x + 25, '<ellipse rx="70" ry="12" fill="url(#pool)" opacity=".5"/>') for x in lamps], road + 22)
    dashes = ''.join(rect(x, H - 9, 44, 3.4, '#cfe0ff', 1.7) for x in range(0, L + W + 90, 90))
    spokes = ''.join(f'<g transform="rotate({k * 72})">{path("M-1.700 0L-1.300-6.500L-4.600-13.800M1.700 0L1.300-6.500L4.600-13.800")}</g>' for k in range(5))
    spokes = f'<g stroke="#dbeaff" stroke-width="1.700" stroke-linejoin="round">{spokes}</g>'

    big = 1.06 if phone else 1.2       # car size

    def wheel(x, r):
        """Dark wheel well, tire, rim, a brake caliper that stays still, and spokes that turn at road speed."""
        turn = 2 * math.pi * r * big / v
        return circ(x, -r + .5, r + 2.3, '#010208') + at(x, -r, circ(0, 0, r, '#000', 'stroke="#1c3f8a" stroke-width="1"') + f'<g transform="scale({f(r / 18)})">' + circ(0, 0, 14.6, '#0a1230', f'stroke="{ICE}" stroke-width="1.3"')
                         + path('M7.500-9A11.700 11.700 0 0 1 11.500 2L8 1.500A8 8 0 0 0 5.200-6Z', AQUA) + move(spokes, [(0, 0), (turn, 360)], turn, 'rotate') + circ(0, 0, 2.6, ICE) + '</g>')
    beam = '<ellipse cx="190" cy="-15" rx="100" ry="13" fill="url(#pool)" opacity=".8" transform="rotate(5 104 -26)"/><ellipse cx="205" cy="-2" rx="92" ry="9" fill="url(#pool)"/><ellipse cx="103" cy="-25" rx="20" ry="13" fill="url(#lampglow)"/>'
    car = '<ellipse cy="-1" rx="138" ry="12" fill="url(#under)"/>' + beam + move(car_side(), [(0, 0, 0), (.4, 0, -.8), (.8, 0, 0)], .8) + wheel(-64, 19.5) + wheel(66, 18.5)
    sx = W * .72
    shoot = fade(move(path('M0 0L-46-15', 'none', 'stroke="url(#shoot)" stroke-width="2.2" stroke-linecap="round"'), [(0, sx, 34), (4, sx, 34), (4.9, sx + 150, 83), (dur, sx + 150, 83)], dur), [(0, 0), (4, 0), (4.15, 1), (4.6, 1), (4.9, 0), (dur, 0)], dur)
    defs = (grad('sky', [(0, '#010208', 1), (.5, '#050d2a', 1), (.86, '#0c398f', 1), (1, '#2f9df5', 1)]) + glow('moonglow', '#6fbcff', .5) + CAR_DEFS + grad('moon', [(0, '#ffffff', 1), (1, '#cfe6ff', 1)])
            + grad('sea', [(0, '#1c6fd0', 1), (.45, '#092766', 1), (1, '#030817', 1)])
            + grad('shoot', [(0, '#ffffff', 0), (1, '#ffffff', 1)], 1, 1) + grad('fadeout', [(0, '#fff', .4), (1, '#fff', 0)]))
    mirror = f'<mask id="mir">{rect(0, water, W, rail - water, "url(#fadeout)")}</mask><g mask="url(#mir)"><g transform="translate(0 {shore + water}) scale(1 -1)">{skyline}</g></g>'
    inner = (rect(0, 0, W, shore + 1, 'url(#sky)') + stars(W, shore * .7, 34 if phone else 66, 12) + shoot + moon + skyline + numbers
             + rect(0, water, W, H - water, 'url(#sea)') + mirror + trail + ripples + rect(0, shore, W, quay, '#050b20') + rect(0, water - 1, W, 1.4, '#3f8cff', 0, 'opacity=".7"') + months
             + rect(0, rail + 8, W, H - rail, '#060b1c') + rect(0, road, W, H - road, '#04060f') + scroll(posts + copies(side, rail + 12)) + rect(0, rail - 2, W, 3, '#1d3f8f', 1.5) + scroll(pools + dashes)
             + at(128 if phone else 300, H - 17, f'<g transform="scale({big})">{car}</g>'))
    return inner, W, H, defs


def panel(d, w, y, phone):
    """The stats under the scene. The best day is purple, like the best week above it."""
    cells = [('PAST YEAR', d.total, plural(d.total, 'contribution')), ('BEST DAY', d.best, d.best_date), ('ACTIVE DAYS', d.active, ''),
             ('LONGEST STREAK', d.streak, plural(d.streak, 'day')), ('PULL REQUESTS', d.pulls, 'opened'), ('PROJECTS', d.repos, 'public')]
    color = lambda l: VIOLET if l == 'BEST DAY' else '#ffffff'
    if phone:
        out = rect(0, y, w, 172, NAVY) + rect(0, y, w, 2, AQUA)
        for i, (l, v, s) in enumerate(cells):
            x, yy = 20 + (i % 2) * 212, y + 27 + (i // 2) * 50
            used = len(str(v)) * 27 * EM + 8
            out += text(x, yy, l, AQUA, 15) + text(x, yy + 26, v, color(l), 27, weight=700)
            if s:
                out += text(x + used, yy + 25, s, '#a9c6f2', fit(s, 15, 206 - used), weight=500)
        return out
    wide = [max(len(l) * 12 * EM, len(str(v)) * 25 * EM + (7 + len(s) * 13 * EM if s else 0)) for l, v, s in cells]
    gap, x = (w - 40 - sum(wide)) / (len(cells) - 1), 20
    out = rect(0, y, w, 64, NAVY) + rect(0, y, w, 2, AQUA)
    for (l, v, s), cw in zip(cells, wide):
        out += text(x, y + 23, l, AQUA, 12) + text(x, y + 50, v, color(l), 25, weight=700)
        if s:
            out += text(x + len(str(v)) * 25 * EM + 7, y + 49, s, '#a9c6f2', 13, weight=500)
        x += cw + gap
    return out


def banner(d, phone):
    global _anim_id, _keyframes_css
    _anim_id = 0
    _keyframes_css = []
    inner, w, h, defs = scene(d, phone)
    full_h = h + (172 if phone else 64)
    facts = ', '.join((f'{d.total} {plural(d.total, "contribution")} in the past year', f'best day {d.best} on {d.best_date.title()}', f'{d.active} active {plural(d.active, "day")}',
                       f'longest streak {d.streak} {plural(d.streak, "day")}', f'{d.pulls} pull {plural(d.pulls, "request")} opened', f'{d.repos} public {plural(d.repos, "project")}'))
    style = f'<style>{"".join(_keyframes_css)}</style>' if _keyframes_css else ''
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {full_h}" width="{w}" height="{full_h}" role="img" aria-labelledby="t d" font-family="{FONT}">'
            f'<title id="t">Midnight cruise</title><desc id="d">A blue sports car drives a coast road at night. Across the bay is a skyline of the last 14 weeks, where each tower is one week of GitHub contributions. {facts}.</desc>'
            f'{style}'
            f'<defs>{defs}<clipPath id="card"><rect width="{w}" height="{full_h}" rx="14"/></clipPath><clipPath id="scene"><rect width="{w}" height="{h}"/></clipPath></defs>'
            f'<g clip-path="url(#card)"><g clip-path="url(#scene)">{inner}</g>{panel(d, w, h, phone)}</g></svg>\n')


def main():
    global FREEZE
    if len(sys.argv) > 1:
        raw = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'))
    else:
        raw = fetch()
    check(raw, datetime.datetime.now(datetime.timezone.utc).date())
    d, pictures = Stats(raw), {}
    for phone in (False, True):
        for still in (False, True):
            FREEZE = 4.6 if still else None
            name = 'midnight-cruise' + ('-phone' if phone else '') + ('-still' if still else '') + '.svg'
            pictures[name] = banner(d, phone)
            xml.etree.ElementTree.fromstring(pictures[name])      # stops here if the picture is broken
    # nothing is saved until all four pictures are fine
    OUT.mkdir(exist_ok=True)
    for name, svg in pictures.items():
        (OUT / name).write_text(svg, encoding='utf-8', newline='\n')
    print(f'{d.total} contributions, {d.pulls} pull requests, {d.repos} projects, latest release: {d.release}, last updated: {d.updated}')


if __name__ == '__main__':
    main()
