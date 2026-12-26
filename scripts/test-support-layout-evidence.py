"""Synthetic acceptance-contract controls; NOT live-browser evidence."""
import json
from functools import lru_cache
from importlib import import_module
from pathlib import Path
import tempfile
import unittest
from urllib.parse import quote
from feedback_flow_evidence import EXPECTED
from support_layout_evidence import CASES, CHECKS, SHOTS, verify

png = lru_cache(maxsize=3)(import_module('test-feedback-flow-evidence').png)


def _motion(reduced):
    position = {'scale': 1, 'y': 0}
    return {'reduced': reduced, 'base': {'bg': 'white'}, 'hover': {'bg': 'grey', 'hover': True},
            'press': {'active': True, 'durationMs': 0 if reduced else 120,
                      'scale': 1, 'y': 0 if reduced else 1},
            'released': {'active': False, **position},
            'samples': [{'t': 1, 'active': True, 'scale': 1, 'y': 0 if reduced else .3},
                        {'t': 17, 'active': True, 'scale': 1, 'y': 0 if reduced else .7}]}


def _panel(width, prefix, hrefs):
    targets, clicks = [], []
    for i, href in enumerate(hrefs):
        targets.append({'label': f'{prefix}-{i}', 'href': href, 'focused': True,
                        'before': {'shadow': 'none'}, 'focus': {'focusVisible': True, 'outline': 'solid', 'outlineWidth': 2},
                        'point': {'rect': {'x': 12, 'y': 100, 'w': 100, 'h': 44}, 'headerBottom': 44,
                                  'points': [{'x': x, 'y': y, 'hit': True} for x, y in
                                             [(62, 122), (16, 104), (108, 104), (16, 140), (108, 140)]]}})
        clicks.append([{'href': href, 'external': href.startswith(('mailto:', 'https://')), 'blocked': True, 'detail': 1}])
    return {'geometry': {'viewport': width, 'documentWidth': width, 'overflow': [], 'overlap': [],
                         'main': {'x': 0, 'right': width}, 'links': [{'href': h} for h in hrefs]},
            'visual': {'rows': [{'ratio': 6, 'font': 15, 'clipped': False}], 'ratioMin': 6, 'fontMin': 15, 'clipped': []},
            'intro': {'font': 15, 'line': 24}, 'targets': targets, 'clicks': clicks,
            'normalMotion': _motion(False), 'reducedMotion': _motion(True)}


def make_fixture(root):
    root = Path(root); root.mkdir(parents=True)
    rows = []
    for locale, profiles in CASES.items():
        path = f'/{locale}'; data = EXPECTED[locale]; mail = data['contactMail']
        template = mail + '?subject=' + quote(data['subject'], safe='') + '&body=' + quote(data['body'], safe='')
        for width, theme in profiles:
            contact = _panel(width, 'contact', [path+'/feedback', mail, data['githubHref'], path, path+'/feedback', path+'/privacy', path+'/terms'])
            contact['rows'] = [dict(containsIcon=True, containsHint=True, horizontal=True, iconReady=True,
                                    ariaName='Heading', titleText='Heading', ariaDescription='Description', hintText='Description',
                                    titleFont=16, bodyFont=15, bodyLine=24, section={'y': y, 'bottom': y+100},
                                    icon={'right': 40, 'y': y+12, 'bottom': y+44}, title={'x': 50, 'y': y+15, 'bottom': y+38})
                               for y in (100, 200, 300)]
            feedback = _panel(width, 'feedback', [template, mail, path+'/privacy', path+'/terms', path+'/contact'])
            feedback.update(description={'font': 15, 'line': 24}, footer={'links': 3, 'bottom': 844}, template=template)
            shots = [f'{locale}-{width}-{theme}-{tag}.png' for tag in SHOTS]
            for name in shots:(root/name).write_bytes(png(width))
            rows.append(dict(locale=locale, width=width, theme=theme, result='PASS', checks={k: True for k in CHECKS},
                             errors=[], blockedRequests=[], navigation=[path+'/feedback', path+'/contact', path+'/feedback'],
                             contact=contact, feedback=feedback, screens=shots))
    (root/'report.json').write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')
    return root


class SupportContract(unittest.TestCase):
    def test_structural_controls(self):
        for fault in ('ok', 'missing-case', 'tiny-target', 'obstruction', 'motion-frame', 'wrong-template',
                      'wrong-navigation', 'font', 'missing-png', 'bad-png', 'symlink', 'duplicate-key', 'sealed-tamper'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                root = make_fixture(Path(tmp)/'fixture')
                if fault == 'ok':
                    self.assertEqual(verify(root, create=True), verify(root)); continue
                report = root/'report.json'; rows = json.loads(report.read_text()); first = rows[0]
                shot = root/first['screens'][0]
                if fault == 'missing-case':rows.pop()
                elif fault == 'tiny-target':first['contact']['targets'][0]['point']['rect']['h'] = 43.99
                elif fault == 'obstruction':first['feedback']['targets'][0]['point']['points'][4]['hit'] = False
                elif fault == 'motion-frame':first['contact']['reducedMotion']['samples'][0]['scale'] = .98
                elif fault == 'wrong-template':first['feedback']['template'] += 'invalid'
                elif fault == 'wrong-navigation':first['navigation'][0] = '/en/privacy'
                elif fault == 'font':first['contact']['visual']['rows'][0]['font'] = 10
                elif fault == 'missing-png':shot.unlink()
                elif fault == 'bad-png':shot.write_bytes(shot.read_bytes()+b'x')
                elif fault == 'symlink':
                    original = Path(tmp)/'original.png'; original.write_bytes(shot.read_bytes()); shot.unlink(); shot.symlink_to(original)
                elif fault == 'sealed-tamper':
                    verify(root, create=True); first['blockedRequests'].append('https://example.invalid/blocked')
                encoded = json.dumps(rows, ensure_ascii=False)
                if fault == 'duplicate-key':encoded = encoded.replace('"locale": "en"', '"locale":"en","locale":"en"', 1)
                report.write_text(encoded, encoding='utf-8')
                with self.assertRaises(ValueError):verify(root, create=True)


if __name__ == '__main__':unittest.main()
