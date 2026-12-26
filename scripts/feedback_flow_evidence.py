"""Verify six localized contact flows and every original screenshot."""
from visual_evidence_integrity import digest_file,evidence_root,png_dimensions,read_json,require,verify_manifest

EXPECTED={'en': {'badge': 'Email feedback',
        'body': '[Description]\n'
                'Please briefly describe the issue or suggestion:\n'
                '\n'
                '[Target URL]\n'
                '(If applicable, provide a public or redacted example link)\n'
                '\n'
                '[Environment]\n'
                '(e.g., Win 11 / Chrome 120 / iOS 17)\n',
        'contactHint': 'Feedback guide\n'
                       '\n'
                       'Read the feedback instructions and use the pre-filled email template.',
        'contactMail': 'mailto:guodongbuding66@gmail.com',
        'feedbackIntro': 'Send bug reports, questions, and feature suggestions by email. Nothing you submit '
                         'by email is posted publicly here.',
        'feedbackNav': 'Feedback',
        'githubHref': 'https://github.com/guodongbuding66-spec/galaxy-downloader/issues',
        'githubLabel': 'View GitHub issues',
        'h2': 'Contact support by email',
        'heading': 'Feedback',
        'mailAddress': 'guodongbuding66@gmail.com',
        'mailHint': 'guodongbuding66@gmail.com\n'
                    '\n'
                    'Email the support team directly. Do not send passwords, tokens or private links.',
        'meta': 'Send bug reports, questions, and feature suggestions by email. Nothing you submit by email '
                'is posted publicly here.',
        'subject': '[Feedback] Galaxy Downloader',
        'terms': [],
        'title': 'Feedback | sparkdownloader'},
 'es': {'badge': 'Comentarios por correo',
        'body': '[Descripción]\n'
                'Describa brevemente el problema o sugerencia:\n'
                '\n'
                '[URL de Destino]\n'
                '(Si corresponde, proporciona un enlace público o un ejemplo anonimizado)\n'
                '\n'
                '[Entorno]\n'
                '(ej. Win 11 / Chrome 120 / iOS 17)\n',
        'contactHint': 'Guía de comentarios\n'
                       '\n'
                       'Consulta las instrucciones y utiliza la plantilla de correo preparada.',
        'contactMail': 'mailto:guodongbuding66@gmail.com',
        'feedbackIntro': 'Envía preguntas, informes de errores o sugerencias de funciones por correo '
                         'electrónico. El contenido del correo no se publica aquí.',
        'feedbackNav': 'Comentarios',
        'githubHref': 'https://github.com/guodongbuding66-spec/galaxy-downloader/issues',
        'githubLabel': 'Ver incidencias de GitHub',
        'h2': 'Contactar con soporte por correo',
        'heading': 'Comentarios',
        'mailAddress': 'guodongbuding66@gmail.com',
        'mailHint': 'guodongbuding66@gmail.com\n'
                    '\n'
                    'Escribe directamente al equipo de soporte. No envíes contraseñas, tokens ni enlaces '
                    'privados.',
        'meta': 'Envía preguntas, informes de errores o sugerencias de funciones por correo electrónico. El '
                'contenido del correo no se publica aquí.',
        'subject': '[Feedback] Galaxy Downloader',
        'terms': [],
        'title': 'Comentarios | sparkdownloader'},
 'ja': {'badge': 'メールでの連絡',
        'body': '【問題の概要】\n'
                '問題または提案を簡潔に説明してください：\n'
                '\n'
                '【対象URL】\n'
                '(該当する場合は公開リンクまたは機密情報を除去した例を記載してください)\n'
                '\n'
                '【利用環境】\n'
                '(例：Win 11 / Chrome 120 / iOS 17)\n',
        'contactHint': 'フィードバックガイド\n\nフィードバックの説明を確認し、入力済みのメールテンプレートを利用できます。',
        'contactMail': 'mailto:guodongbuding66@gmail.com',
        'feedbackIntro': '不具合報告、質問、機能提案はメールでお寄せください。メールの内容がこのサイトで公開されることはありません。',
        'feedbackNav': 'フィードバック',
        'githubHref': 'https://github.com/guodongbuding66-spec/galaxy-downloader/issues',
        'githubLabel': 'GitHub の Issue を見る',
        'h2': 'メールでサポートに連絡',
        'heading': 'フィードバック',
        'mailAddress': 'guodongbuding66@gmail.com',
        'mailHint': 'guodongbuding66@gmail.com\n\nサポートチームに直接メールを送信できます。パスワード、トークン、非公開リンクは送らないでください。',
        'meta': '不具合報告、質問、機能提案はメールでお寄せください。メールの内容がこのサイトで公開されることはありません。',
        'subject': '[Feedback] Galaxy Downloader',
        'terms': [],
        'title': 'フィードバック | sparkdownloader'},
 'ru': {'badge': 'Обратная связь по почте',
        'body': '[Описание]\n'
                'Кратко опишите проблему или предложение:\n'
                '\n'
                '[Целевая ссылка]\n'
                '(Если применимо, укажите публичную или обезличенную ссылку)\n'
                '\n'
                '[Окружение]\n'
                '(Например, Win 11 / Chrome 120 / iOS 17)\n',
        'contactHint': 'Руководство по обратной связи\n'
                       '\n'
                       'Прочитайте инструкции и воспользуйтесь подготовленным шаблоном письма.',
        'contactMail': 'mailto:guodongbuding66@gmail.com',
        'feedbackIntro': 'Отправляйте вопросы, сообщения об ошибках и предложения по электронной почте. '
                         'Содержимое письма не публикуется на этом сайте.',
        'feedbackNav': 'Обратная связь',
        'githubHref': 'https://github.com/guodongbuding66-spec/galaxy-downloader/issues',
        'githubLabel': 'Посмотреть задачи GitHub',
        'h2': 'Связаться с поддержкой по почте',
        'heading': 'Отзывы',
        'mailAddress': 'guodongbuding66@gmail.com',
        'mailHint': 'guodongbuding66@gmail.com\n'
                    '\n'
                    'Напишите напрямую в службу поддержки. Не отправляйте пароли, токены и закрытые ссылки.',
        'meta': 'Отправляйте вопросы, сообщения об ошибках и предложения по электронной почте. Содержимое '
                'письма не публикуется на этом сайте.',
        'subject': '[Feedback] Galaxy Downloader',
        'terms': ['Используйте этот инструмент только для законного и авторизованного доступа к контенту.',
                  'Не используйте услугу для обхода оплаты, членства или защиты авторских прав.',
                  'Вы несете ответственность за использование загруженных файлов.',
                  'Функциональность сервиса может изменяться в любое время без предварительного '
                  'уведомления.'],
        'title': 'Отзывы | sparkdownloader'},
 'zh': {'badge': '邮件反馈',
        'body': '【问题描述】\n'
                '请简要描述遇到的问题或建议：\n'
                '\n'
                '【目标链接】\n'
                '(如涉及解析失败，请提供公开或脱敏的示例链接)\n'
                '\n'
                '【设备与环境】\n'
                '(例：Win 11 / Chrome 120 / iOS 17)\n',
        'contactHint': '查看反馈指南\n\n查看反馈说明，并使用预填的邮件模板。',
        'contactMail': 'mailto:guodongbuding66@gmail.com',
        'feedbackIntro': '通过电子邮件提交问题、错误报告或功能建议。邮件内容不会在本站公开发布。',
        'feedbackNav': '反馈',
        'githubHref': 'https://github.com/guodongbuding66-spec/galaxy-downloader/issues',
        'githubLabel': '查看 GitHub 问题与建议',
        'h2': '通过邮件联系支持',
        'heading': '反馈',
        'mailAddress': 'guodongbuding66@gmail.com',
        'mailHint': 'guodongbuding66@gmail.com\n\n直接给支持团队发送邮件。请勿发送密码、令牌或私密链接。',
        'meta': '通过电子邮件提交问题、错误报告或功能建议。邮件内容不会在本站公开发布。',
        'subject': '[Feedback] Galaxy Downloader',
        'terms': [],
        'title': '反馈｜sparkdownloader'},
 'zh-tw': {'badge': '郵件回饋',
           'body': '【問題描述】\n'
                   '請簡要描述遇到的問題或建議：\n'
                   '\n'
                   '【目標連結】\n'
                   '(如涉及解析失敗，請提供公開或已移除敏感資訊的範例連結)\n'
                   '\n'
                   '【設備與環境】\n'
                   '(例：Win 11 / Chrome 120 / iOS 17)\n',
           'contactHint': '查看回饋指南\n\n查看回饋說明，並使用預填的郵件範本。',
           'contactMail': 'mailto:guodongbuding66@gmail.com',
           'feedbackIntro': '透過電子郵件提交問題、錯誤回報或功能建議。郵件內容不會在本站公開發布。',
           'feedbackNav': '反饋',
           'githubHref': 'https://github.com/guodongbuding66-spec/galaxy-downloader/issues',
           'githubLabel': '查看 GitHub 問題與建議',
           'h2': '透過郵件聯絡支援',
           'heading': '回饋',
           'mailAddress': 'guodongbuding66@gmail.com',
           'mailHint': 'guodongbuding66@gmail.com\n\n直接寄信給支援團隊。請勿寄送密碼、權杖或私人連結。',
           'meta': '透過電子郵件提交問題、錯誤回報或功能建議。郵件內容不會在本站公開發布。',
           'subject': '[Feedback] Galaxy Downloader',
           'terms': [],
           'title': '回饋｜sparkdownloader'}}
CHECKS={'noOverflow', 'distinctContactHints', 'githubIssuesLink', 'localizedNav', 'localizedMetaDescription', 'stableMailRoutingSubject', 'localizedHeading', 'redactedTemplate', 'sameSupportAddress', 'noPublicPromise', 'localizedMeta', 'noPageErrors', 'distinctBadge'}
def inspect(root):
    root=evidence_root(root)
    rows=read_json(root/'report.json')
    expected_cases={(locale,width) for locale in EXPECTED for width in (390,1366)}
    require(isinstance(rows,list) and len(rows)==len(expected_cases),'Missing localized feedback cases')
    seen=set(); files={'report.json'}
    for r in rows:
        locale,width=r['locale'],r['width']
        require((locale,width) in expected_cases and (locale,width) not in seen,'Duplicate or unexpected feedback case')
        seen.add((locale,width))
        checks=CHECKS|({'localizedTerms'} if locale=='ru' else set())
        require(set(r['checks'])==checks and all(v is True for v in r['checks'].values()),'Failed or missing feedback checks')
        require(all(r[k]==v for k,v in EXPECTED[locale].items()),'Wrong localized feedback text, link or mail routing')
        require(r['errors']==[] and isinstance(r['externalBlocked'],int) and r['externalBlocked']>=0,'Unexpected browser errors or route receipts')
        shots=('contact','feedback','nav','terms') if locale=='ru' else ('contact','feedback','nav')
        for shot in shots:
            name=f'{locale}-{width}-{shot}.png'
            require(png_dimensions(root/name)==(width,844),'Wrong feedback screenshot viewport')
            files.add(name)
    require(seen==expected_cases and {p.name for p in root.iterdir()}-{'manifest.json'}==files,'Wrong feedback evidence inventory')
    return {name:digest_file(root/name) for name in sorted(files)}
def verify(root,create=False):
    return verify_manifest(root,inspect(root),create,'Raw localized feedback evidence changed')
