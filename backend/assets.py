"""One public asset allowlist, shared with the browser and static builder."""
import json
from pathlib import Path
from functools import lru_cache

FRONTEND = Path(__file__).resolve().parent.parent / 'frontend'
CORE = ('index.html', 'admissions.html', 'app.js', 'platform-api.js',
        'shared-requests.js', 'nickname-policy.js', 'themes.js', 'themes.css', 'styles.css',
        '5bmath-logo.svg', '5bmath-icon.svg',
        'manifest.webmanifest', '5bmath-app-192.png', '5bmath-app-512.png', '5bmath-app-maskable-512.png', 'apple-touch-icon.png', 'demo-rectangle.svg',
        'mascots.webp', 'admissions.js', 'admissions.css')


def public_assets():
    source = (FRONTEND / 'runtime-assets.js').read_text(encoding='utf-8')
    manifest = json.loads(source.split('/* RUNTIME_MANIFEST_START */', 1)[1]
                          .split('/* RUNTIME_MANIFEST_END */', 1)[0])
    files = set(CORE) | set(manifest['files'])
    files.update(('legal.css','legal.js','website-shell.css','support-center.js','support-center.css','checkout-readiness.css'))
    files.update(('family-app.js','family-app.css',
                  'question-access-admin.js','question-access-admin.css','question-access-page.js'))
    files.update(('family-profiles.js', 'family-profiles.css', 'family-parent.svg','app-shell.js','app-shell.css'))
    files.update(('context-skinning/index.html', 'context-skinning.js', 'context-skinning.css'))
    files.update(('school-exams/index.html','school-exams.js','school-exams.css'))
    files.update(('learning-journey/student.html','learning-journey/staff.html','learning-journey.js','learning-journey.css','visual-manipulatives.js'))
    files.update(('email-center/index.html','email-center.js','email-center.css'))
    files.update(('weekly-reports/index.html','weekly-reports.js','weekly-reports.css'))
    files.update(('sgk-math.js','free-sgk-bank.js','free-sgk-bank.css','free-sgk-bank/index.html'))
    files.update(('free-sgk-demo/index.html','free-sgk-demo.js','free-sgk-demo.css'))
    for folder in ('arena-art', 'theme-art'):
        for item in (FRONTEND / folder).rglob('*'):
            if item.is_file() and item.suffix in ('.webp', '.png', '.svg', '.json', '.js'):
                files.add(item.relative_to(FRONTEND).as_posix())
    files.update(('question-actions.js','question-actions.css','question-feedback-staff.js'))
    for name in files:
        resolved = (FRONTEND / name).resolve()
        if not resolved.is_relative_to(FRONTEND.resolve()) or not resolved.is_file():
            raise ValueError('Invalid public asset: ' + name)
    return {'/' + name: name for name in files} | {'/': 'index.html'}


@lru_cache(maxsize=2)
def _redirects(version):
    source=(FRONTEND/'runtime-assets.js').read_text(encoding='utf-8')
    manifest=json.loads(source.split('/* RUNTIME_MANIFEST_START */',1)[1].split('/* RUNTIME_MANIFEST_END */',1)[0])
    return manifest.get('redirects',{})


def legacy_redirect(route):
    """Retired public pages have a compatibility redirect, never a page mount."""
    redirects=_redirects((FRONTEND/'runtime-assets.js').stat().st_mtime_ns)
    if route in redirects:return redirects[route]
    if route+'/'in redirects:return redirects[route+'/']
    if route.startswith('/ui-review/'):return '/goc-hoc-tap/'
    return None
