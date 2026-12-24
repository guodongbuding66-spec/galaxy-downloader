import { describe, expect, it } from 'vitest'

import { extractSocialPostFromHtml, extractWebDocumentFromHtml } from '@/lib/web-document'

describe('web document parser', () => {
    it('extracts Shopify product copy, gallery images and product video', () => {
        const html = `
            <html>
              <head>
                <meta property="og:title" content="Garden Storage Shed">
                <meta property="og:description" content="Weather-resistant outdoor storage for garden tools.">
                <meta property="og:image" content="https://cdn.shopify.com/s/files/1/product-main.jpg">
                <script type="application/ld+json">
                  {
                    "@type":"Product",
                    "name":"Garden Storage Shed",
                    "description":"Weather-resistant outdoor storage for garden tools.",
                    "image":[
                      "https://cdn.shopify.com/s/files/1/product-main.jpg",
                      "https://cdn.shopify.com/s/files/1/product-side.webp"
                    ],
                    "video":{"contentUrl":"https://cdn.shopify.com/videos/c/o/v/product-demo.mp4"}
                  }
                </script>
              </head>
              <body><img data-src="https://cdn.shopify.com/s/files/1/product-detail.jpg"></body>
            </html>`

        const parsed = extractWebDocumentFromHtml('https://example-shop.com/products/garden-shed', html)
        expect(parsed).not.toBeNull()
        expect(parsed?.platform).toBe('shopify')
        expect(parsed?.documentType).toBe('product')
        expect(parsed?.title).toBe('Garden Storage Shed')
        expect(parsed?.description).toContain('Weather-resistant')
        expect(parsed?.images.map((item) => item.downloadUrl)).toContain('https://cdn.shopify.com/s/files/1/product-side.webp')
        expect(parsed?.videos[0]?.downloadVideoUrl).toBe('https://cdn.shopify.com/videos/c/o/v/product-demo.mp4')
    })

    it('extracts WeChat article body and lazy-loaded images', () => {
        const html = `
            <html><head>
              <meta property="og:title" content="新品发布">
              <meta name="author" content="iSUNOR">
              <meta property="og:image" content="https://mmbiz.qpic.cn/mmbiz_jpg/cover/0">
            </head><body>
              <div id="js_content">
                <p>这是公众号正文第一段。</p>
                <p>这是公众号正文第二段，包含产品介绍。</p>
                <img data-src="https://mmbiz.qpic.cn/mmbiz_jpg/photo1/0">
                <img data-src="https://mmbiz.qpic.cn/mmbiz_jpg/photo2/0">
              </div>
              <div id="js_toobar3">toolbar</div>
            </body></html>`

        const parsed = extractWebDocumentFromHtml('https://mp.weixin.qq.com/s/demo', html)
        expect(parsed?.platform).toBe('wechat')
        expect(parsed?.documentType).toBe('article')
        expect(parsed?.author).toBe('iSUNOR')
        expect(parsed?.textContent).toContain('公众号正文第一段')
        expect(parsed?.textContent).toContain('公众号正文第二段')
        expect(parsed?.images.length).toBeGreaterThanOrEqual(3)
    })

    it('extracts Douyin image-note media and caption from hydration JSON', () => {
        const html = `
            <html><head>
              <meta property="og:title" content="周末花园改造">
              <script id="__DATA__" type="application/json">
                {
                  "aweme": {
                    "desc": "周末花园改造，记录一下完成效果。",
                    "images": [
                      {"url":"https://p3-sign.douyinpic.com/tos-cn-i-0813/photo-a.jpeg"},
                      {"url":"https://p3-sign.douyinpic.com/tos-cn-i-0813/photo-b.jpeg"},
                      {"url":"https://p3-sign.douyinpic.com/tos-cn-i-0813/photo-c.jpeg"}
                    ]
                  }
                }
              </script>
            </head></html>`

        const parsed = extractWebDocumentFromHtml('https://www.douyin.com/note/123456', html)
        expect(parsed?.platform).toBe('douyin')
        expect(parsed?.documentType).toBe('post')
        expect(parsed?.description).toContain('周末花园改造')
        expect(parsed?.images).toHaveLength(3)
    })

    it('extracts an Instagram photo carousel and caption from hydration JSON', () => {
        const html = `
            <html><head>
              <meta property="og:title" content="Backyard project">
              <meta property="og:description" content="Finished the backyard project today.">
              <script id="__DATA__" type="application/json">
                {
                  "shortcode_media": {
                    "edge_media_to_caption": {"edges":[{"node":{"text":"Finished the backyard project today."}}]},
                    "edge_sidecar_to_children": {"edges":[
                      {"node":{"display_url":"https://scontent.cdninstagram.com/photo-a.jpg","is_video":false}},
                      {"node":{"display_url":"https://scontent.cdninstagram.com/photo-b.jpg","is_video":false}},
                      {"node":{"display_url":"https://scontent.cdninstagram.com/photo-c.jpg","is_video":false}}
                    ]}
                  }
                }
              </script>
            </head></html>`

        const parsed = extractWebDocumentFromHtml('https://www.instagram.com/p/ABC123/', html)
        expect(parsed?.platform).toBe('instagram')
        expect(parsed?.documentType).toBe('post')
        expect(parsed?.description).toContain('backyard project')
        expect(parsed?.images).toHaveLength(3)
    })

    it('does not convert a video-only social post into a one-image document result', () => {
        const html = `
            <html><head>
              <meta property="og:title" content="Video post">
              <meta property="og:description" content="This is a normal video post.">
              <meta property="og:image" content="https://scontent.cdninstagram.com/video-poster.jpg">
              <meta property="og:video" content="https://video.cdninstagram.com/post.mp4">
              <meta property="og:type" content="video.other">
            </head></html>`

        expect(extractWebDocumentFromHtml('https://www.instagram.com/p/VIDEO123/', html)).toBeNull()
    })

    it('keeps mixed media carousels in the document result', () => {
        const html = `
            <html><head>
              <meta property="og:title" content="Mixed carousel">
              <meta property="og:description" content="Two photos and one short clip.">
              <script type="application/json">
                {
                  "items": [
                    {"image_url":"https://pbs.twimg.com/media/photo-a.jpg"},
                    {"image_url":"https://pbs.twimg.com/media/photo-b.jpg"},
                    {"video_url":"https://video.twimg.com/ext_tw_video/clip.mp4"}
                  ]
                }
              </script>
            </head></html>`

        const parsed = extractWebDocumentFromHtml('https://x.com/example/status/123', html)
        expect(parsed?.platform).toBe('x')
        expect(parsed?.images).toHaveLength(2)
        expect(parsed?.videos).toHaveLength(1)
    })

    it('labels major commerce platforms instead of collapsing them into generic', () => {
        const fixtures: Array<[string, string]> = [
            ['https://www.amazon.com/dp/B000000001', 'amazon'],
            ['https://www.ebay.com/itm/123456', 'ebay'],
            ['https://www.aliexpress.com/item/100500000000.html', 'aliexpress'],
            ['https://www.alibaba.com/product-detail/example_1600000000000.html', 'alibaba'],
        ]
        const html = `
            <meta property="og:title" content="Product">
            <meta property="og:description" content="A product description with enough text for document parsing.">
            <meta property="og:image" content="https://cdn.example.com/product.jpg">
        `

        for (const [url, platform] of fixtures) {
            expect(extractWebDocumentFromHtml(url, html)?.platform).toBe(platform)
        }
    })
})

describe('strict social gallery extraction',()=>{
    it('selects only the requested Douyin post and preserves signed image source',()=>{
        const html='<script id="RENDER_DATA" type="application/json">'+JSON.stringify({items:[
            {aweme_id:'999',desc:'unrelated',images:[{url_list:['https://p1.douyinpic.com/unrelated.jpg']}]},
            {aweme_id:'123',desc:'作品\n#标签',images:[{originalUrl:'https://p1.douyinpic.com/original?sign=abc',url_list:['https://p1.douyinpic.com/preview.jpg']},{url_list:['https://evil.example.com/x.jpg']}]}
        ]})+'</script>'
        const result=extractSocialPostFromHtml('https://www.douyin.com/note/123',html)
        expect(result?.textContent).toBe('作品\n#标签')
        expect(result?.images).toEqual([{index:1,url:'https://p1.douyinpic.com/original?sign=abc',downloadUrl:'https://p1.douyinpic.com/original?sign=abc'}])
        expect(extractSocialPostFromHtml('https://www.douyin.com/note/456',html)).toBeNull()
    })
    it('selects a matching Xiaohongshu note and excludes unrelated thumbnail',()=>{
        const html='<script type="application/json">'+JSON.stringify({note:{noteId:'abc123',desc:'正文',imageList:[{urlDefault:'https://sns-webpic-qc.xhscdn.com/source',urlPre:'https://sns-webpic-qc.xhscdn.com/preview'}]}})+'</script>'
        expect(extractSocialPostFromHtml('https://www.xiaohongshu.com/explore/abc123',html)?.images[0]?.url).toBe('https://sns-webpic-qc.xhscdn.com/source')
    })
})

describe('XHS hydration assignment',()=>{
    it('accepts bounded inert JSON with undefined without changing quoted text',()=>{
        const html='<script>window.__INITIAL_STATE__ = {"note":{"noteDetailMap":{"abc":{"note":{"noteId":"abc","desc":"undefined in a string","imageList":[{"originalUrl":"https://img.xhscdn.com/source?sig=123","infoList":[{"imageScene":"WB_DFT","url":"https://img.xhscdn.com/default"}]}],"optional":undefined}}}}};</script>'
        const result=extractSocialPostFromHtml('https://www.xiaohongshu.com/explore/abc',html)
        expect(result?.textContent).toBe('undefined in a string')
        expect(result?.images[0]?.downloadUrl).toBe('https://img.xhscdn.com/source?sig=123')
    })
    it('does not evaluate script expressions or unrelated payload',()=>{
        const html='<script>window.__INITIAL_STATE__={"noteId":"abc","imageList":[{"url":"https://img.xhscdn.com/source"}]};alert(1)</script>'
        expect(extractSocialPostFromHtml('https://www.xiaohongshu.com/explore/abc',html)).toBeNull()
    })
})

describe('Wikimedia Commons named raster file pages', () => {
    const original = 'https://upload.wikimedia.org/wikipedia/commons/4/44/Flower_photos.jpg'
    const thumbnail = 'https://thumb.wikimedia.org/wikipedia/commons/thumb/4/44/Flower_photos.jpg/960px-Flower_photos.jpg'
    const page = 'https://commons.wikimedia.org/wiki/File:Flower_photos.jpg'

    it('returns exactly one matching original, not the HTML page, thumbnail variants or license icons', () => {
        const html = `<html><head>
          <meta property="og:title" content="File:Flower photos.jpg - Wikimedia Commons">
          <meta property="og:image" content="${thumbnail}">
          <script type="application/ld+json">{"image":"${page}"}</script>
        </head><body>
          <a href="https://upload.wikimedia.org/wikipedia/commons/e/e0/Other.jpg">Related</a>
          <div class="fullImageLink" id="file"><a href="${original}?utm_source=commons.wikimedia.org&amp;utm_content=original">
            <img src="${thumbnail}" srcset="${thumbnail} 1x, ${original} 2x" alt="File:Flower photos.jpg">
          </a></div>
          <a href="${original}">Original file</a>
          <img src="https://thumb.wikimedia.org/wikipedia/commons/thumb/5/52/Cc-zero.svg/40px-Cc-zero.svg.png">
          <img src="https://commons.wikimedia.org/static/images/footer-logo.png">
        </body></html>`
        const parsed = extractWebDocumentFromHtml(page, html)
        expect(parsed?.documentType).toBe('gallery')
        expect(parsed?.images).toEqual([{ index: 1, url: original, downloadUrl: original }])
        expect(parsed?.videos).toEqual([])
    })

    it('does not accept look-alike domains, untrusted redirects or thumbnail paths', () => {
        const html = `<a href="https://upload.wikimedia.org.attacker.invalid/wikipedia/commons/4/44/Flower_photos.jpg">wrong host</a>
          <a href="https://upload.wikimedia.org/wikipedia/commons/thumb/4/44/Flower_photos.jpg/960px-Flower_photos.jpg">thumb</a>
          <a href="https://upload.wikimedia.org/wikipedia/commons/4/44/Different.jpg">wrong file</a>
          <a href="${page}">HTML</a>
          <img src="${thumbnail}">`
        expect(extractWebDocumentFromHtml(page, html)).toBeNull()
    })

    it('decodes Unicode and comma-containing names and supports canonical index.php file links', () => {
        const filename = '花园,_测试.png'
        const url = 'https://upload.wikimedia.org/wikipedia/commons/a/ab/' + encodeURIComponent(filename)
        const html = `<a href="${url}?utm_source=test">source</a>`
        const fromWiki = 'https://commons.wikimedia.org/wiki/File%3A' + encodeURIComponent(filename)
        const fromIndex = 'https://commons.wikimedia.org/w/index.php?title=' + encodeURIComponent('File:' + filename)
        for (const source of [fromWiki, fromIndex]) {
            expect(extractWebDocumentFromHtml(source, html)?.images[0]?.downloadUrl).toBe(url)
        }
    })

    it('does not change ordinary Commons category galleries or non-Commons webpage parsing', () => {
        const html = `<article><img src="${original}"><img src="https://upload.wikimedia.org/wikipedia/commons/e/e0/Other.jpg"></article>`
        expect(extractWebDocumentFromHtml('https://commons.wikimedia.org/wiki/Category:Flowers', html)?.images).toHaveLength(2)
        expect(extractWebDocumentFromHtml('https://example.invalid/wiki/File:Flower_photos.jpg', html)?.images).toHaveLength(2)
    })
})

describe('Pexels single-photo pages', () => {
    const page = 'https://www.pexels.com/photo/yellow-rose-750174/'
    const original = 'https://images.pexels.com/photos/750174/pexels-photo-750174.jpeg'
    const related = 'https://images.pexels.com/photos/917001/pexels-photo-917001.jpeg'
    const resized = original + '?auto=compress&h=627&w=1200'

    it('keeps the explicitly exposed original and excludes recommendations and malformed page links', () => {
        const html = `<head><meta property="og:image" content="${resized}"><title>Yellow Rose</title></head>
          <body><img src="${resized}"><img src="${original}"><img src="${related}">
          <img src="${page}This%20photo%20couldn%27t%20be%20deleted">
          <img src="https://images.pexels.com.attacker.invalid/photos/750174/fake.jpeg">
          <video src="https://example.invalid/unrelated.mp4"></video></body>`
        const parsed = extractWebDocumentFromHtml(page, html)
        expect(parsed?.documentType).toBe('gallery')
        expect(parsed?.images).toEqual([{ index: 1, url: original, downloadUrl: original }])
        expect(parsed?.videos).toEqual([])
    })

    it('keeps a proven rendition when no original is exposed and does not guess a new URL', () => {
        const html = `<meta property="og:image" content="${resized}"><img src="${related}">`
        expect(extractWebDocumentFromHtml(page, html)?.images[0]?.downloadUrl).toBe(resized)
    })

    it('does not mistake related photos for the requested photo or alter generic gallery pages', () => {
        const html = `<article><img src="${related}"><img src="https://images.pexels.com/photos/9123/pexels-photo-9123.jpg"></article>`
        expect(extractWebDocumentFromHtml(page, html)).toBeNull()
        expect(extractWebDocumentFromHtml('https://www.pexels.com/search/flowers/', html)?.images).toHaveLength(2)
    })
})

describe('Project Gutenberg current HTML ebook pages', () => {
    const source = 'https://www.gutenberg.org/cache/epub/42/pg42-images.html'

    it('extracts the complete bounded book body and excludes the surrounding license/navigation images', () => {
        const html = `<head><meta name="dc.title" content="Example Book"><meta name="dc.creator" content="Example Author">
          <meta property="og:image" content="https://www.gutenberg.org/logo.png"></head><body>
          <header id="pg-header">*** START OF THE PROJECT GUTENBERG EBOOK EXAMPLE BOOK ***<img src="/header.png"></header>
          <h1>Example chapter</h1><p>Beginning of a substantial paragraph of text.</p>
          <img src="images/illustration.jpg">
          <p>End of the final paragraph of the book.</p>
          <footer id="pg-footer">*** END OF THE PROJECT GUTENBERG EBOOK EXAMPLE BOOK ***
          <p>Boilerplate license text outside the book.</p><img src="/footer.png"></footer></body>`
        const parsed = extractWebDocumentFromHtml(source, html)
        expect(parsed?.documentType).toBe('article')
        expect(parsed?.author).toBe('Example Author')
        expect(parsed?.textContent).toContain('Beginning of a substantial paragraph')
        expect(parsed?.textContent).toContain('End of the final paragraph')
        expect(parsed?.textContent).not.toContain('Boilerplate license')
        expect(parsed?.images.map(item => item.downloadUrl)).toEqual(['https://www.gutenberg.org/cache/epub/42/images/illustration.jpg'])
    })

    it('fails closed for a current ebook page lacking the complete book markers, not a cover-only false success', () => {
        const html = '<head><meta property="og:image" content="https://example.invalid/cover.png"></head><article>partial page</article>'
        expect(extractWebDocumentFromHtml(source, html)).toBeNull()
        expect(extractWebDocumentFromHtml('https://example.invalid/cache/epub/42/pg42-images.html', html)?.images).toHaveLength(1)
    })
})

describe('Imgur primary gallery media', () => {
    const postId = 'NO4GBcn'
    const page = `https://imgur.com/gallery/example-title-${postId}`
    const original = 'https://i.imgur.com/3fwPGji.png'
    const next = 'https://i.imgur.com/9vA5xYT.jpg'
    function primary(media: unknown[], id = postId) {
        const payload = { id, title: 'An example', privacy: 'public', media }
        return '<script>window.postDataJSON=' + JSON.stringify(JSON.stringify(payload)) + '</script>'
    }
    function image(id: string, url: string, mime_type: string, ext: string) {
        return { id, url, mime_type, ext, type: 'image' }
    }

    it('retains primary originals and ordered multiple images, not covers, recommendations or duplicates', () => {
        const html = `<meta property="og:image" content="https://i.imgur.com/3fwPGjih.jpg">
          <img src="https://i.imgur.com/reco123.jpg">` + primary([
            image('3fwPGji',original,'image/png','png'),
            image('9vA5xYT',next,'image/jpeg','jpg'),
            image('3fwPGji',original+'?fb','image/png','png'),
        ])
        const expected = [original,next]
        for(const source of [page, `https://imgur.com/a/${postId}`]){
            const parsed = extractWebDocumentFromHtml(source, html)
            expect(parsed?.documentType).toBe('gallery')
            expect(parsed?.images.map(i=>i.downloadUrl)).toEqual(expected)
            expect(parsed?.videos).toEqual([])
        }
    })

    it('declines mixed and unverified albums rather than silently claiming a complete image-only result', () => {
        const valid = image('3fwPGji',original,'image/png','png')
        const invalidEntries = [
            {id:'abc1234',type:'video',mime_type:'video/mp4',url:'https://i.imgur.com/abc1234.mp4'},
            image('evil123','https://i.imgur.com.attacker.invalid/evil123.png','image/png','png'),
            image('wrong01','https://i.imgur.com/wrong99.png','image/png','png'),
            image('wrong02','https://i.imgur.com/wrong02.svg','image/svg+xml','svg'),
            {id:'3fwPGji',type:'video',mime_type:'video/mp4',url:'https://i.imgur.com/3fwPGji.mp4'},
        ]
        for (const invalid of invalidEntries) {
            expect(extractWebDocumentFromHtml(page, primary([valid,invalid]))).toBeNull()
            expect(extractWebDocumentFromHtml(page, primary([invalid,valid]))).toBeNull()
        }
    })

    it('rejects unrelated or malformed primary media instead of treating a cover as the requested album', () => {
        const fallback = '<meta property="og:image" content="https://i.imgur.com/3fwPGjih.jpg"><img src="https://i.imgur.com/reco123.jpg">'
        expect(extractWebDocumentFromHtml(page, fallback+primary([image('3fwPGji',original,'image/png','png')], 'other01'))).toBeNull()
        expect(extractWebDocumentFromHtml(page, fallback+primary([{id:'abc1234',type:'video',mime_type:'video/mp4',url:'https://i.imgur.com/abc1234.mp4'}]))).toBeNull()
        expect(extractWebDocumentFromHtml(page, fallback+'<script>window.postDataJSON=alert(1)</script>')).toBeNull()
        expect(extractWebDocumentFromHtml('https://example.invalid/gallery/abc1234','<article><img src="'+original+'"></article>')?.images).toHaveLength(1)
    })
})

describe('Threads current post identity and content guard', () => {
    const source='https://www.threads.com/@nasa/post/DeaX_rOGaz-'
    const image='https://scontent.cdninstagram.com/v/t51/actual-image.jpg'
    const video='https://scontent.cdninstagram.com/v/t51/actual-video.mp4'

    it('rejects a site-wide shell with no requested post identity or content', () => {
        const html='<head><title>Threads</title></head><img src="https://static.cdninstagram.com/"><img src="https://static.xx.fbcdn.net/rsrc.php/v3/y1/r/interface.gif">' +
            Array.from({length:130},(_,i)=>'<img src="https://static.cdninstagram.com/rsrc.php/'+i+'/interface.gif">').join('')
        expect(extractWebDocumentFromHtml(source,html)).toBeNull()
        expect(extractWebDocumentFromHtml('https://www.threads.net/@nasa/post/DeaX_rOGaz-',html)).toBeNull()
    })

    it('accepts the matching canonical metadata and actual post image but not global interface assets or suggestions', () => {
        const html=`<head><title>NASA on Threads</title><link rel="canonical" href="${source}">
          <meta property="og:description" content="A real public post about a view from space.">
          <meta property="og:image" content="${image}">
          </head><img src="https://static.cdninstagram.com/ui.png"><img src="https://scontent.cdninstagram.com/recommended.jpg">`
        const parsed=extractWebDocumentFromHtml(source,html)
        expect(parsed?.platform).toBe('threads')
        expect(parsed?.textContent).toContain('real public post')
        expect(parsed?.images.map(i=>i.url)).toEqual([image])
    })

    it('keeps actual mixed image/video metadata belonging to the matching post, not unrelated records', () => {
        const html='<script type="application/json">'+JSON.stringify({
            posts:[
                {code:'other',caption:{text:'Unrelated'},image:'https://scontent.cdninstagram.com/recommended.jpg'},
                {code:'DeaX_rOGaz-',caption:{text:'Real mixed post'},images:[{url:image}],videos:[{url:video}],user:{username:'nasa',image:'https://scontent.cdninstagram.com/avatar.jpg'},replies:[{image:'https://scontent.cdninstagram.com/reply.jpg'}]},
            ],
        })+'</script>'
        const parsed=extractWebDocumentFromHtml(source,html)
        expect(parsed?.textContent).toBe('Real mixed post')
        expect(parsed?.images.map(i=>i.url)).toEqual([image])
        expect(parsed?.videos.map(v=>v.downloadVideoUrl)).toEqual([video])
    })

    it('does not accept a canonical URL with only generic marketing text and static UI or a non-post Threads page', () => {
        const shell = `<title>Threads</title><link rel="canonical" href="${source}"><meta property="og:description" content="Say more with Threads, join the conversation and connect with people."><meta property="og:image" content="https://static.cdninstagram.com/interface.png">`
        expect(extractWebDocumentFromHtml(source,shell)).toBeNull()
        expect(extractWebDocumentFromHtml(source,shell.replace('<title>Threads</title>','<title>Log in | Threads</title>'))).toBeNull()
        const loginShell = '<title>Log in to Threads</title><link rel="canonical" href="'+source+'"><meta property="og:description" content="Log in or sign up to Threads to see this post.">'
        expect(extractWebDocumentFromHtml(source,loginShell)).toBeNull()
        const actualCaption = 'Say more with Threads, join the conversation and connect with people.'
        const realRecord = '<script type="application/json">'+JSON.stringify({code:'DeaX_rOGaz-',caption:{text:actualCaption}})+'</script>'
        expect(extractWebDocumentFromHtml(source,realRecord)?.textContent).toBe(actualCaption)
        expect(extractWebDocumentFromHtml('https://www.threads.com/@nasa','<title>Threads</title><img src="https://static.cdninstagram.com/rsrc.php/one.png"><img src="https://static.cdninstagram.com/two.png">')).toBeNull()
    })

    it('accepts a verified text-only post and does not alter generic pages on other domains', () => {
        const html=`<link rel="canonical" href="${source}"><meta property="og:description" content="This post contains only real public text.">`
        expect(extractWebDocumentFromHtml(source,html)?.textContent).toContain('real public text')
        expect(extractWebDocumentFromHtml('https://example.invalid/article/cosmos','<article><img src="https://cdn.example.invalid/picture.jpg"></article>')?.images).toHaveLength(1)
        expect(extractWebDocumentFromHtml(source,`<title>Threads</title><link rel="canonical" href="${source}"><meta property="og:image" content="https://static.cdninstagram.com/interface.png">`)).toBeNull()
    })
})
