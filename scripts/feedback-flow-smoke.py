from __future__ import annotations
import argparse, asyncio, json
from pathlib import Path
from playwright.async_api import async_playwright
LOCALES=("zh","zh-tw","en","ja","es","ru")
OLD_PUBLIC={"zh":"公开讨论","zh-tw":"公開討論","en":"public feedback","ja":"公開フィードバック","es":"feedback público","ru":"публичный отзыв"}
OLD_CONTACT={"zh":"公开讨论","zh-tw":"公開討論","en":"public","ja":"公開","es":"públic","ru":"публич"}
LOCALIZED={"zh":"反馈","zh-tw":"回饋","en":"Feedback","ja":"フィードバック","es":"Comentarios","ru":"Отзывы"}
NAV={"zh":"反馈","zh-tw":"反饋","en":"Feedback","ja":"フィードバック","es":"Comentarios","ru":"Обратная связь"}
REDACTED={"zh":"公开或脱敏","zh-tw":"公開或已移除敏感資訊","en":"public or redacted","ja":"公開リンクまたは機密情報を除去","es":"enlace público o un ejemplo anonimizado","ru":"публичную или обезличенную"}
async def run(args):
    import urllib.parse as url
    args.evidence.mkdir(parents=True,exist_ok=False)
    rows=[]
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=args.chromium,args=["--disable-dev-shm-usage","--disable-background-networking","--disable-component-update","--disable-sync","--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
        try:
            for locale in LOCALES:
                for width in (390,1366):
                    context=await browser.new_context(viewport={"width":width,"height":844},service_workers="block",color_scheme="light",reduced_motion="reduce")
                    errors=[];external=[]
                    async def route(r):
                        u=r.request.url
                        if u.startswith(args.origin+"/") and r.request.method=="GET" and not url.urlsplit(u).path.startswith("/api/"):await r.continue_()
                        else:
                            if not u.startswith(args.origin+"/") and not u.startswith(("http://127.0.0.1:17836/","http://127.0.0.1:17837/","http://localhost:17836/","http://localhost:17837/")):external.append(u)
                            await r.abort()
                    await context.route("**/*",route)
                    page=await context.new_page();page.on("pageerror",lambda err: errors.append(str(err)))
                    await page.goto(args.origin+"/"+locale+"/contact",wait_until="domcontentloaded")
                    await page.locator("main h1").wait_for(state="visible")
                    contact=page.locator("main section").first
                    link=contact.locator("a")
                    contact_text=(await contact.locator("[data-support-title]").inner_text())+"\n\n"+(await contact.locator("[data-support-description]").inner_text())
                    mail_section=page.locator("main section").nth(1)
                    mail_card=(await mail_section.locator("[data-support-title]").inner_text())+"\n\n"+(await mail_section.locator("[data-support-description]").inner_text())
                    contact_mail=await page.locator("main section").nth(1).locator("a").get_attribute("href")
                    github_label=await page.locator("main section").nth(2).locator("[data-support-title]").inner_text()
                    github_href=await page.locator("main section").nth(2).locator("a").get_attribute("href")
                    contact_overflow=await page.evaluate("document.documentElement.scrollWidth>innerWidth")
                    await page.screenshot(path=str(args.evidence/f"{locale}-{width}-contact.png"))
                    await link.click()
                    await page.wait_for_url(args.origin+"/"+locale+"/feedback")
                    await page.locator("main h1").wait_for(state="visible")
                    main=page.locator("main")
                    feedback_intro=await main.locator("div.max-w-2xl p").first.inner_text()
                    heading=await page.locator("main h1").inner_text()
                    title=await page.title()
                    mailto=await main.locator("a[data-feedback-template]").get_attribute("href")
                    direct_mailto=await main.locator("a[data-feedback-direct]").get_attribute("href")
                    parsed=url.urlsplit(mailto)
                    params=url.parse_qs(parsed.query)
                    subject=params.get("subject",[""])[0]
                    body=params.get("body",[""])[0]
                    badge=await main.locator("div.max-w-2xl > div").first.inner_text()
                    h2=await main.locator("h2").first.inner_text()
                    meta=await page.locator("meta[name=description]").get_attribute("content")
                    profile=await page.locator(f"header a[href='/{locale}/feedback']").first.get_attribute("aria-label") if await page.locator(f"header a[href='/{locale}/feedback']").count() else ""
                    overflow=await page.evaluate("document.documentElement.scrollWidth>innerWidth")
                    await page.screenshot(path=str(args.evidence/f"{locale}-{width}-feedback.png"))
                    checks={"noPublicPromise":OLD_PUBLIC[locale] not in feedback_intro,"localizedHeading":heading==LOCALIZED[locale],"localizedMeta":LOCALIZED[locale] in title,"stableMailRoutingSubject":subject=="[Feedback] Galaxy Downloader","distinctContactHints":contact_text.splitlines()[-1]!=mail_card.splitlines()[-1],"githubIssuesLink":github_href=="https://github.com/guodongbuding66-spec/galaxy-downloader/issues" and bool(github_label),"sameSupportAddress":contact_mail==direct_mailto=="mailto:"+parsed.path,"redactedTemplate":REDACTED[locale] in body,"distinctBadge":badge!=h2 and bool(badge.strip()) and bool(h2.strip()),"localizedMetaDescription":meta==feedback_intro,"noOverflow":not contact_overflow and not overflow,"noPageErrors":not errors}
                    if locale=="ru":
                        await page.goto(args.origin+"/ru/terms",wait_until="domcontentloaded")
                        terms=await page.locator("main li").all_inner_texts()
                        checks["localizedTerms"]=terms[-1]=="Функциональность сервиса может изменяться в любое время без предварительного уведомления."
                        await page.screenshot(path=str(args.evidence/f"{locale}-{width}-terms.png"))
                    else: terms=[]
                    # Actual header/nav on homepage if static route omitted shared header.
                    await page.goto(args.origin+"/"+locale,wait_until="domcontentloaded")
                    nav=page.locator(f"header a[href='/{locale}/feedback']")
                    await nav.first.wait_for(state="visible")
                    actual_nav=await nav.first.get_attribute("aria-label")
                    checks["localizedNav"]=actual_nav==NAV[locale]
                    checks["noPageErrors"]=not errors
                    await page.screenshot(path=str(args.evidence/f"{locale}-{width}-nav.png"))
                    rows.append(dict(locale=locale,width=width,checks=checks,heading=heading,title=title,contactHint=contact_text,mailHint=mail_card,feedbackIntro=feedback_intro,subject=subject,feedbackNav=actual_nav,githubHref=github_href,githubLabel=github_label,contactMail=contact_mail,mailAddress=parsed.path,body=body,badge=badge,h2=h2,meta=meta,terms=terms,errors=errors,externalBlocked=len(external)))
                    print(locale,width,[k for k,v in checks.items() if not v],flush=True)
                    await context.close()
        finally:await browser.close()
    (args.evidence/"report.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
    if not all(all(x["checks"].values()) for x in rows):raise SystemExit(1)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--origin",required=True);p.add_argument("--chromium",default=None);p.add_argument("--evidence",type=Path,required=True);a=p.parse_args();from urllib.parse import urlsplit; origin=urlsplit(a.origin); assert origin.scheme=="http" and origin.hostname=="127.0.0.1" and origin.port and not origin.path and not origin.query and not origin.fragment and not origin.username;asyncio.run(run(a))
