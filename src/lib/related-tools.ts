import type { Locale } from './i18n/config';

export const CARGOFIT_URL = 'https://container-load-planner.pages.dev/app';
export const CARGOFIT_COPY: Record<Locale, { name: string; detail: string }> = {
    zh: { name: '装柜智算', detail: '比较装柜布局，查看三维装载指导。' },
    'zh-tw': { name: '裝櫃智算', detail: '比較裝櫃配置，查看三維裝載指引。' },
    en: { name: 'Container Load Planner', detail: 'Compare loading layouts and view 3D loading instructions.' },
    ja: { name: 'コンテナ積載プランナー', detail: '積載配置を比較し、3D 積載手順を確認できます。' },
    es: { name: 'Planificador de carga', detail: 'Compara distribuciones y consulta instrucciones de carga en 3D.' },
    ru: { name: 'Планировщик загрузки', detail: 'Сравнивайте схемы размещения и смотрите инструкции по загрузке в 3D.' },
};
