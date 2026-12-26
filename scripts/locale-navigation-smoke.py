"""Real browser regression: selecting a language closes the mobile sheet.

Run against the local production build; no external network or media.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


LANG = {'en': 'English', 'zh': '简体中文', 'zh-tw': '繁體中文', 'ja': '日本語', 'es': 'Español', 'ru': 'Русский'}
MORE = {'en': 'More tools', 'zh': '其他工具', 'zh-tw': '其他工具', 'ja': 'その他のツール', 'es': 'Más herramientas', 'ru': 'Другие инструменты'}


def smoke(origin, executable, screens=None):
    if screens: screens.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        options = {'args': ['--disable-dev-shm-usage']}
        if executable:
            options['executable_path'] = executable
        browser = p.chromium.launch(**options)
        try:
            for width in (390, 1366):
                mobile = width == 390
                ctx = browser.new_context(viewport={'width': width, 'height': 844}, has_touch=mobile, service_workers='block')
                def local_only(route):
                    u = urlsplit(route.request.url)
                    if (u.scheme, u.netloc) != (urlsplit(origin).scheme, urlsplit(origin).netloc) or u.path.startswith('/api/') or route.request.resource_type == 'media':
                        route.abort()
                    else:
                        route.continue_()
                ctx.route('**/*', local_only)
                page = ctx.new_page()
                try:
                    errors = []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    locales = list(LANG)
                    cases = [(i, current, '') for i, current in enumerate(locales)] + [(0, 'en', '/image-converter')]
                    for i, current, suffix in cases:
                        target = locales[(i + 1) % len(locales)]
                        initial = f'{origin}/{current}{suffix}?keep=QA%26Q#main-content'
                        page.goto(initial, wait_until='domcontentloaded')
                        sheet = page.get_by_role('dialog')
                        trigger = page.locator('header [data-mobile-nav-trigger]')
                        if mobile:
                            trigger.tap()
                            lang = sheet.get_by_role('button', name=LANG[current], exact=True)
                            lang.tap()
                        else:
                            dictionary_path = Path(__file__).resolve().parents[1] / 'src/lib/i18n/dictionaries' / (current + '.json')
                            switch = json.loads(dictionary_path.read_text())['page']['switchLanguageLabel']
                            lang = page.locator('header').get_by_role('button', name=switch, exact=True)
                            expect(lang).to_be_enabled(timeout=15000)  # Cold SSR control intentionally inert until hydrated.
                            lang.press('Enter')
                        # Re-selecting the current language is not navigation. It
                        # should release only the nested menu, not the parent sheet.
                        current_option = page.get_by_role('menuitemradio', name=LANG[current], exact=True)
                        if mobile:
                            current_option.tap()
                        else:
                            current_option.press('Enter')
                        expect(page).to_have_url(initial)
                        expect(page.get_by_role('menu')).to_have_count(0)
                        expect(lang).to_be_focused()
                        if mobile:
                            expect(sheet).to_be_visible()
                            lang.tap()
                            page.keyboard.press('Escape')
                            expect(page.get_by_role('menu')).to_have_count(0)
                            expect(sheet).to_be_visible()
                            expect(lang).to_be_focused()
                            lang.tap()
                        else:
                            lang.press('Enter')
                        option = page.get_by_role('menuitemradio', name=LANG[target], exact=True)
                        if mobile:
                            option.tap()
                        else:
                            option.press('Enter')
                        expect(page).to_have_url(f'{origin}/{target}{suffix}?keep=QA%26Q#main-content')
                        expect(page.get_by_role('menu')).to_have_count(0)
                        expect(sheet).to_have_count(0, timeout=3000)
                        if mobile:
                            expect(trigger).to_be_focused(timeout=3000)
                        else:
                            # The visible header control is localized again after navigation.
                            dest_dictionary = Path(__file__).resolve().parents[1] / 'src/lib/i18n/dictionaries' / (target + '.json')
                            dest_switch = json.loads(dest_dictionary.read_text())['page']['switchLanguageLabel']
                            expect(page.locator('header').get_by_role('button', name=dest_switch, exact=True)).to_be_focused(timeout=3000)
                        assert not page.evaluate('getComputedStyle(document.body).pointerEvents === "none"')
                        if suffix:
                            # The converter has no footer: interact with an actual
                            # converter control instead of testing a hidden link.
                            select = page.locator('main select').first
                            select.select_option('image/webp')
                            expect(select).to_have_value('image/webp')
                            assert not errors, errors
                            print(json.dumps({'width': width, 'from': current, 'to': target, 'path': suffix, 'query_hash': 'retained', 'converter': 'operable'}), flush=True)
                            continue
                        if not mobile:
                            # Common dialog primitive must inherit the selected locale,
                            # including dialogs which do not pass their own close label.
                            dest = json.loads(dest_dictionary.read_text())
                            for tag, label in [('tools', MORE[target]), ('changelog', dest['changelog']['title'])]:
                                opener = page.locator('header').get_by_role('button', name=label, exact=True)
                                opener.click()
                                expect(sheet).to_be_visible()
                                close = sheet.get_by_role('button', name=dest['audioTool']['closeButton'], exact=True)
                                expect(close).to_be_visible()
                                if screens: page.screenshot(path=str(screens/f'{target}-{tag}.png'))
                                close.click()
                                expect(sheet).to_have_count(0, timeout=3000)
                            print(json.dumps({'locale':target,'localized_dialogs':2,'close':dest['audioTool']['closeButton']},ensure_ascii=False),flush=True)
                        privacy = page.locator(f'footer a[href="/{target}/privacy"]')
                        if mobile:
                            privacy.tap()
                        else:
                            privacy.press('Enter')
                        expect(page).to_have_url(f'{origin}/{target}/privacy')
                        assert not errors, errors
                        print(json.dumps({'width': width, 'from': current, 'to': target, 'drawer': 'closed', 'privacy': 'opened'}, ensure_ascii=False), flush=True)
                finally:
                    ctx.close()
        finally:
            browser.close()


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--origin', required=True)
    ap.add_argument('--chromium')
    ap.add_argument('--screens',type=Path)
    args = ap.parse_args()
    parsed = urlsplit(args.origin)
    if parsed.scheme != 'http' or parsed.hostname not in ('localhost', '127.0.0.1', '::1') or parsed.username or parsed.password or parsed.path not in ('', '/') or parsed.query or parsed.fragment:
        ap.error('Only a local HTTP origin is supported')
    smoke(args.origin.rstrip('/'), args.chromium,args.screens)
