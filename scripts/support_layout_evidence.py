"""Strictly check the captured support layout, interaction samples, and raw PNGs.
The verifier checks captured evidence; it does not attest browser authenticity.
"""
import argparse
from urllib.parse import parse_qs, urlsplit
from feedback_flow_evidence import EXPECTED
from visual_evidence_integrity import digest_file, evidence_root, png_dimensions, read_json, require, verify_manifest

CASES = {'en': [(1366, 'light'), (320, 'dark')], 'zh': [(320, 'light'), (1366, 'dark')],
         'zh-tw': [(390, 'light'), (1366, 'dark')], 'ja': [(390, 'dark'), (320, 'light')],
         'es': [(390, 'light'), (320, 'dark')], 'ru': [(1366, 'dark'), (320, 'light')]}
CHECKS = {'contactAndFeedbackTargets44', 'fullHorizontalSupportRows', 'readableTypography',
          'normalTextContrast', 'noOverflowOrOverlap', 'compactMobileContact', 'desktopFooterVisible',
          'precisePaths', 'allActualClicksCapturedSafely', 'realKeyboardAndRelatedNavigation',
          'guideMotion', 'guideReducedMotion', 'templateMotion', 'templateReducedMotion', 'noPageErrors'}
SHOTS = ('contact', 'feedback', 'guide-hover', 'guide-press', 'guide-release', 'guide-reduced-press',
         'template-hover', 'template-press', 'template-release', 'template-reduced-press')


def _motion(sample, reduced):
    base, hover, press, released = (sample[k] for k in ('base', 'hover', 'press', 'released'))
    distance = lambda v: abs(v['scale'] - 1) + abs(v['y'])
    require(sample['reduced'] is reduced and hover['hover'] is True and press['active'] is True
            and released['active'] is False and distance(released) < .001, 'Invalid pointer interaction')
    samples = sample['samples']
    require(isinstance(samples, list) and len(samples) >= 2 and all(a['t'] < b['t'] for a, b in zip(samples, samples[1:])),
            'Missing or non-increasing actual frame samples')
    if reduced:
        require(press['durationMs'] <= .02 and distance(press) < .001
                and all(distance(q) < .001 for q in samples), 'Reduced-motion press moved')
    else:
        final = distance(press)
        require(100 <= press['durationMs'] <= 150 and final > .001 and hover['bg'] != base['bg']
                and any(q['active'] is True and .0001 < distance(q) < final - .0001 for q in samples),
                'No observable normal-motion intermediate frame')


def _typography(v):
    require(v['font'] >= 15 and v['line'] / v['font'] >= 1.45, 'Unreadable support typography')


def _panel(panel, width, hrefs, prefix):
    g, v = panel['geometry'], panel['visual']
    require(g['viewport'] == width and g['documentWidth'] == width and not g['overflow'] and not g['overlap']
            and g['main']['x'] >= -1 and g['main']['right'] <= width + 1, 'Overflow or overlap in support panel')
    require(v['rows'] and not v['clipped'] and v['ratioMin'] == min(x['ratio'] for x in v['rows']) >= 4.5
            and v['fontMin'] == min(x['font'] for x in v['rows']) >= 12
            and all(x['clipped'] is False for x in v['rows']), 'Invalid support contrast or typography')
    require(len(panel['targets']) == len(panel['clicks']) == len(hrefs), 'Missing support target receipts')
    require([x['href'] for x in g['links']] == hrefs, 'Unexpected rendered support links')
    for i, (target, clicks, href) in enumerate(zip(panel['targets'], panel['clicks'], hrefs)):
        require(target['label'] == f'{prefix}-{i}' and target['href'] == href, 'Wrong support link')
        p, state, before = target['point'], target['focus'], target['before']
        rect = p['rect']
        ring = (state['outline'] not in ('none', 'hidden') and state['outlineWidth'] >= 2) or (
            state['shadow'] != 'none' and state['shadow'] != before['shadow'])
        require(rect['w'] >= 44 and rect['h'] >= 44 and target['focused'] is True and state['focusVisible'] is True
                and ring and len(p['points']) == 5, 'Target too small or missing keyboard focus')
        expected_points = ((rect['x'] + rect['w'] / 2, rect['y'] + rect['h'] / 2),
                           (rect['x'] + 4, rect['y'] + 4), (rect['x'] + rect['w'] - 4, rect['y'] + 4),
                           (rect['x'] + 4, rect['y'] + rect['h'] - 4),
                           (rect['x'] + rect['w'] - 4, rect['y'] + rect['h'] - 4))
        require(all(x['hit'] is True and 0 <= x['x'] <= width and p['headerBottom'] <= x['y'] <= 844
                    and abs(x['x'] - ex) < .01 and abs(x['y'] - ey) < .01
                    for x, (ex, ey) in zip(p['points'], expected_points)), 'Support target obstructed')
        require(len(clicks) == 1 and clicks[0] == {'href': href, 'external': href.startswith(('mailto:', 'https://')),
                                                  'blocked': True, 'detail': 1}, 'Wrong intercepted support click')
    _typography(panel['intro'])
    _motion(panel['normalMotion'], False)
    _motion(panel['reducedMotion'], True)


def inspect(root):
    root = evidence_root(root)
    rows = read_json(root / 'report.json')
    expected_cases = {(locale, w, theme) for locale, cases in CASES.items() for w, theme in cases}
    require(isinstance(rows, list) and len(rows) == len(expected_cases), 'Wrong support case count')
    seen, files = set(), {'report.json'}
    for r in rows:
        locale, width, theme = r['locale'], r['width'], r['theme']
        key = (locale, width, theme)
        require(key in expected_cases and key not in seen, 'Duplicate or unexpected support case')
        seen.add(key)
        require(r['result'] == 'PASS' and set(r['checks']) == CHECKS and all(v is True for v in r['checks'].values())
                and r['errors'] == [], 'Failed or missing support checks')
        expected = EXPECTED[locale]
        path = f'/{locale}'
        contact, feedback = r['contact'], r['feedback']
        mail, github, template = expected['contactMail'], expected['githubHref'], feedback['template']
        mailto = urlsplit(template)
        require(mailto.scheme == 'mailto' and not mailto.netloc and not mailto.fragment
                and mailto.path == expected['mailAddress'] and parse_qs(mailto.query) == {
                    'subject': [expected['subject']], 'body': [expected['body']]}, 'Wrong localized email template')
        _panel(contact, width, [path+'/feedback', mail, github, path, path+'/feedback', path+'/privacy', path+'/terms'], 'contact')
        _panel(feedback, width, [template, mail, path+'/privacy', path+'/terms', path+'/contact'], 'feedback')
        _typography(feedback['description'])
        contact_rows = contact['rows']
        require(len(contact_rows) == 3 and all(row['containsIcon'] is True and row['containsHint'] is True
                and row['horizontal'] is True and row['iconReady'] is True and row['ariaName'] == row['titleText']
                and row['ariaDescription'] == row['hintText'] and row['titleFont'] >= 16 and row['bodyFont'] >= 15
                and row['bodyLine'] / row['bodyFont'] >= 1.45 and row['icon']['right'] <= row['title']['x'] + 2
                and min(row['icon']['bottom'], row['title']['bottom']) > max(row['icon']['y'], row['title']['y'])
                for row in contact_rows), 'Wrong support row geometry')
        require(width >= 768 or contact_rows[-1]['section']['bottom'] - contact_rows[0]['section']['y'] <= 460,
                'Mobile contact group too tall')
        require(feedback['footer']['links'] == 3 and (width < 1000 or feedback['footer']['bottom'] <= 845),
                'Unexpected footer reachability')
        require(r['navigation'] == [path+'/feedback', path+'/contact', path+'/feedback'], 'Missing internal navigation receipts')
        require(isinstance(r['blockedRequests'], list) and all(isinstance(u, str) for u in r['blockedRequests']),
                'Missing blocked network receipts')
        screenshots = {f'{locale}-{width}-{theme}-{tag}.png' for tag in SHOTS}
        require(len(r['screens']) == len(screenshots) and set(r['screens']) == screenshots, 'Missing original support screenshot')
        for name in screenshots:
            require(png_dimensions(root / name) == (width, 844), 'Wrong support screenshot viewport')
        files.update(screenshots)
    require(seen == expected_cases and {p.name for p in root.iterdir()} - {'manifest.json'} == files,
            'Wrong support evidence inventory')
    return {name: digest_file(root / name) for name in sorted(files)}


def verify(root, create=False):
    return verify_manifest(root, inspect(root), create, 'Raw support layout evidence changed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root')
    parser.add_argument('--create', action='store_true')
    args = parser.parse_args()
    print(verify(args.root, args.create))
