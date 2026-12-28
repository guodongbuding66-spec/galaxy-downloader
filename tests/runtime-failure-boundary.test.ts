import {createElement} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'
import {describe,expect,it} from 'vitest'
import {CoreRuntimeRecovery, RuntimeFailureBoundary} from '../src/components/runtime-failure-boundary'
import type {Locale} from '../src/lib/i18n/config'

const labels:Record<Locale,string>={'zh':'重新加载页面','zh-tw':'重新載入頁面','en':'Reload page',
    'ja':'ページを再読み込み','es':'Recargar página','ru':'Перезагрузить страницу'}

describe('client runtime failure isolation',()=>{
    it('does not change a normal rendered tree or add a visible placeholder',()=>{
        const normal = renderToStaticMarkup(createElement(RuntimeFailureBoundary,{fallback:null},createElement('p',null,'Normal content')))
        expect(normal).toBe('<p>Normal content</p>')
        expect(RuntimeFailureBoundary.getDerivedStateFromError()).toEqual({failed:true})
    })
    it('renders six localized, provider-independent native document reload links',()=>{
        for(const [locale,label] of Object.entries(labels)){
            const html=renderToStaticMarkup(createElement(CoreRuntimeRecovery,{locale:locale as Locale}))
            expect(html).toContain('data-core-runtime-recovery')
            expect(html).toContain('role="alert"')
            expect(html).toContain('aria-labelledby="core-runtime-recovery-title"')
            expect(html).toContain('<a href=""')
            expect(html).toContain(label)
            expect(html).toContain('min-h-11')
            expect(html).not.toContain('<script')
            expect(html).not.toContain('onclick')
            expect(html).not.toContain('data-input-recovery')
        }
    })
})
