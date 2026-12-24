import {expect,it} from 'vitest'
import {collectionLabels} from '../src/lib/collection-labels'
import {i18n} from '../src/lib/i18n/config'
it('provides all collection actions, progress stages and input explanations in every supported locale',()=>{
 for(const locale of i18n.locales) {
   const labels=collectionLabels[locale]
   expect(Object.keys(labels).sort()).toEqual(Object.keys(collectionLabels.en).sort())
   expect(Object.values(labels).every(value=>value.trim().length>0)).toBe(true)
 }
 for(const key of ['heading','valid','archivingImages','archivingSubtitles'] as const){
   expect(new Set(i18n.locales.map(locale=>collectionLabels[locale][key])).size).toBe(i18n.locales.length)
 }
})
