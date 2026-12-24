"""Theme navigation regression on local production HTML; no external requests.

The mobile theme control must be within the modal focus scope, not a portal
inert behind it. Desktop theme choices must work without a mouse.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

LABELS = {
    'en': ('Theme', 'Light', 'Dark', 'System', 'Close menu', 'Local Engine'),
    'zh': ('主题', '浅色', '深色', '跟随系统', '关闭菜单', '本地引擎'),
    'zh-tw': ('主題', '淺色', '深色', '跟隨系統', '關閉選單', '本機引擎'),
    'ja': ('テーマ', 'ライト', 'ダーク', 'システム', 'メニューを閉じる', 'ローカルエンジン'),
    'es': ('Tema', 'Claro', 'Oscuro', 'Sistema', 'Cerrar menú', 'Motor local'),
    'ru': ('Тема', 'Светлая', 'Темная', 'Системная', 'Закрыть меню', 'Локальный движок'),
}


def focused(locator):
    return locator.evaluate('(e) => e === document.activeElement')


def smoke(origin, chromium, fixture=False):
    with sync_playwright() as p:
        args = {'args': ['--disable-dev-shm-usage']}
        if chromium:
            args['executable_path'] = chromium
        browser = p.chromium.launch(**args)
        try:
            for locale, (title, light, dark, system, close, engine) in LABELS.items():
                dictionary = json.loads((Path(__file__).resolve().parents[1] / 'src/lib/i18n/dictionaries' / (locale + '.json')).read_text())
                for width, height in ((320, 480), (768, 600)):
                    mobile = width < 768
                    context = browser.new_context(viewport={'width': width, 'height': height}, reduced_motion='reduce', has_touch=mobile, service_workers='block', color_scheme='dark')
                    try:
                        def local_only(route):
                            url = route.request.url
                            path = urlsplit(url).path
                            if not url.startswith(origin + '/') or path.startswith('/api/') or route.request.resource_type == 'media':
                                route.abort()
                            else:
                                route.continue_()
                        context.route('**/*', local_only)
                        page = context.new_page()
                        errors = []
                        page.on('pageerror', lambda e: errors.append(str(e)))
                        page.goto(origin + ('/?locale=' + locale if fixture else '/' + locale), wait_until='domcontentloaded')
                        page.locator('header').get_by_role('link', name=engine, exact=True).wait_for(timeout=20000)
                        if mobile:
                            trigger = page.get_by_role('button', name=dictionary['page']['openMenuLabel'])
                            trigger.tap(timeout=20000)
                            dialog = page.get_by_role('dialog')
                            picker = dialog.get_by_role('combobox', name=title, exact=True)
                            picker.wait_for(timeout=20000)
                            assert picker.evaluate('(e) => !!e.closest("[role=dialog]")')
                            picker.select_option('light')
                            assert 'light' in page.locator('html').get_attribute('class').split()
                            picker.focus()
                            picker.press('ArrowDown')
                            picker.press('Enter')
                            assert picker.input_value() == 'dark'
                            assert 'dark' in page.locator('html').get_attribute('class').split()
                            dialog.get_by_role('button', name=close, exact=True).tap()
                            dialog.wait_for(state='hidden')
                            assert focused(trigger)
                            trigger.tap()
                            dialog.wait_for()
                            # The in-dialog language menu must dismiss only its own
                            # layer; the surrounding mobile navigation is still open.
                            language_trigger = dialog.locator('button[aria-haspopup="menu"]')
                            language_trigger.tap()
                            nested = dialog.get_by_role('menu')
                            nested.wait_for()
                            assert nested.evaluate('(e) => e.contains(document.activeElement)')
                            page.keyboard.press('Escape')
                            nested.wait_for(state='hidden')
                            assert dialog.is_visible() and focused(language_trigger)
                            page.keyboard.press('Escape')
                            dialog.wait_for(state='hidden')
                            assert focused(trigger)
                            # A portal must not lock the desktop after viewport resize.
                            trigger.tap()
                            dialog.wait_for()
                            page.set_viewport_size({'width': 900, 'height': 600})
                            dialog.wait_for(state='hidden')
                            assert not page.evaluate('getComputedStyle(document.body).pointerEvents === "none"')
                            page.locator('header [data-theme-trigger]').wait_for()
                            assert focused(page.locator('header [data-theme-trigger]'))
                        else:
                            trigger = page.get_by_role('button', name=title + ': ' + dark)
                            trigger.wait_for(timeout=20000)
                            trigger.focus()
                            trigger.press('Enter')
                            menu = page.get_by_role('menu', name=title)
                            menu.wait_for()
                            assert focused(menu.get_by_role('menuitemradio', name=dark, exact=True))
                            page.keyboard.press('Home')
                            assert focused(menu.get_by_role('menuitemradio', name=light, exact=True))
                            page.keyboard.press('Enter')
                            menu.wait_for(state='hidden')
                            assert 'light' in page.locator('html').get_attribute('class').split()
                            trigger = page.get_by_role('button', name=title + ': ' + light)
                            assert focused(trigger)
                            trigger.press('ArrowDown')
                            menu.wait_for()
                            page.keyboard.press('End')
                            assert focused(menu.get_by_role('menuitemradio', name=system, exact=True))
                            bounds = menu.bounding_box()
                            assert bounds and bounds['x'] >= 0 and bounds['x'] + bounds['width'] <= width + 1 and bounds['y'] + bounds['height'] <= height + 1, (locale, bounds)
                            page.keyboard.press('Escape')
                            menu.wait_for(state='hidden')
                            assert focused(trigger)
                            trigger.press('Enter')
                            menu.wait_for()
                            page.keyboard.press('Tab')
                            menu.wait_for(state='hidden')
                            assert not focused(trigger)
                            trigger.press('Enter')
                            menu.wait_for()
                            page.set_viewport_size({'width': 390, 'height': 720})
                            menu.wait_for(state='hidden')
                            mobile_trigger = page.locator('header [data-mobile-nav-trigger]')
                            mobile_trigger.wait_for()
                            assert focused(mobile_trigger)
                            assert page.locator('header [data-theme-trigger]').get_attribute('aria-expanded') == 'false'
                        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (locale, width)
                        assert not errors, (locale, width, errors)
                        print(json.dumps({'locale': locale, 'width': width, 'mobile': mobile, 'theme': 'changed', 'keyboard': 'passed', 'focus': 'passed'}, ensure_ascii=False), flush=True)
                    finally:
                        context.close()
        finally:
            browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', required=True)
    parser.add_argument('--chromium')
    parser.add_argument('--static-component-fixture', action='store_true')
    options = parser.parse_args()
    target = urlsplit(options.origin)
    if target.scheme != 'http' or target.hostname not in ('127.0.0.1', 'localhost', '::1') or target.path not in ('', '/') or target.query or target.fragment or target.username or target.password:
        parser.error('Local loopback only')
    smoke(options.origin.rstrip('/'), options.chromium, options.static_component_fixture)
