"""Bundle an explicit source allowlist; never traverse work or local secrets."""
import shutil
import argparse
import importlib.metadata
import hashlib
import zipfile
import json
import tomllib
from urllib.request import urlopen
from urllib.parse import urlsplit
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / 'cloudflare' / 'runtime'
MODULES = ('background_scheduler.py', 'backend_worker.py', 'sqlite_storage.py', 'crypto_compat.py', 'pbkdf2_fallback.py', 'transfer.py', 'learning_storage.py', 'native_learning.py', 'release_bridge.py', 'release_audit.py', 'bounded_release_audit.py', 'bounded_public_metadata.py', 'identity_diagnostics.py', 'clean_release.py', 'core_import.py','delta_release.py','auth_mail_bridge.py')
MODULES += ('room_account_bridge.py',)
BACKEND_MODULES = ('__init__.py', '__main__.py', 'admin_catalogue.py', 'admin_native.py', 'admissions.py', 'ai_feedback.py', 'ai_problem_remainders.py', 'ai_provider.py', 'ai_runtime.py', 'answers.py', 'arena.py', 'arena_qa_source.py', 'arena_questions.py', 'arena_snapshot.py', 'asgi_server.py', 'assets.py', 'backups.py', 'boss_bank.py', 'boss_common.py', 'boss_core.py', 'boss_decks.py', 'boss_events.py', 'boss_import.py', 'bunny_stream.py', 'capacity_jobs.py', 'capacity_worker.py', 'cdnc_answers.py', 'cdnc_assembly.py', 'cdnc_bank.py', 'cdnc_combined.py', 'cdnc_school.py', 'cdnc_semantics.py', 'cdnc_variants.py', 'clean_library.py', 'clock_batch.py', 'content.py', 'content_batch_qa.py', 'content_batch_study.py', 'content_retirement.py', 'context_skinning.py', 'curriculum_samples.py', 'database.py', 'database_concurrency.py', 'demo_seed.py', 'deployment_state.py', 'dictionary_videos.py', 'durable_writes.py', 'entitlement_issue.py', 'entitlement_ledger.py', 'entitlement_reconciliation.py', 'exam_commerce.py', 'family_accounts.py', 'family_cart.py', 'family_catalogue.py', 'family_features.py', 'family_google.py', 'family_personal.py', 'family_referrals.py', 'free_vip_pilot.py', 'game_bank_cache.py', 'game_claims.py', 'game_limits.py', 'game_live.py', 'game_presence.py', 'game_read_pool.py', 'geometry_pilot.py', 'group_game_bots.py', 'group_games.py', 'group_games_qa.py', 'group_question_snapshots.py', 'group_snapshot.py', 'history_projection.py', 'knowledge_catalogue.py', 'learning_catalogue.py', 'learning_identity.py', 'learning_insights.py', 'learning_journey.py', 'learning_update.py', 'lesson_library.py', 'lesson_resources.py', 'local_pilot.py', 'local_test_games.py', 'mail_admin.py', 'mail_delivery.py', 'mail_reports.py', 'mail_webhook.py', 'mascot_ranks.py', 'mascot_unlocks.py', 'mcq_import.py', 'mcq_preview.py', 'member_bank_import.py', 'member_entitlements.py', 'member_exports.py', 'membership.py', 'membership_policy.py', 'nickname_policy.py', 'notifications.py', 'official_paper_access.py', 'payments.py', 'platform_api.py', 'practice_ai.py', 'practice_assessment.py', 'practice_bootstrap.py', 'practice_catalogue.py', 'practice_exam_read.py', 'practice_export.py', 'practice_export_api.py', 'practice_export_check.py', 'practice_exports.py', 'practice_focus.py', 'practice_history.py', 'practice_inventory_cache.py', 'practice_options.py', 'practice_pdf.py', 'practice_preparation.py', 'practice_progress.py', 'practice_projector.py', 'practice_review.py', 'practice_schools.py', 'practice_sessions.py', 'practice_submission.py', 'practice_topics.py', 'practice_wallet_quote.py', 'premium_content.py', 'process_pool_recovery.py', 'public_metadata.py', 'purchased_credits.py', 'qa_study.py', 'question_access.py', 'question_annotations.py', 'question_bank.py', 'question_feedback.py', 'read_memo.py', 'referral_support.py', 'rich_content.py', 'school_catalogue.py', 'school_essay_uploads.py', 'school_exams.py', 'school_native_text.py', 'school_scratchpads.py', 'school_solution_pdf.py', 'scratchpads.py', 'server.py', 'sgk_editorial.py', 'sgk_free_bank.py', 'sgk_lesson_links.py', 'sgk_lesson_supplements.py', 'sgk_reading.py', 'sgk_source_corrections.py', 'signup_trials.py', 'site_visibility.py', 'solution_presentation.py', 'sql_worker.py', 'staff_admin.py', 'staff_api.py', 'staged_exports.py', 'study_retake.py', 'subscription_reversals.py', 'subscriptions.py', 'svg_pdf.py', 'system_settings.py', 'trial_experience.py', 'tuition.py', 'typed_wallet_study.py', 'video_exercises.py', 'wallet_essay_uploads.py', 'wallet_maintenance.py', 'wallet_qa.py', 'wallet_study.py', 'website_legal.py', 'website_support.py', 'weekly_reports.py', 'weekly_reports_mail.py', 'zoom_classroom.py')


BACKEND_MODULES = ('__init__.py', '__main__.py', 'admin_catalogue.py', 'admin_native.py', 'admissions.py', 'ai_feedback.py', 'ai_problem_remainders.py', 'ai_provider.py', 'ai_runtime.py', 'answers.py', 'arena.py', 'arena_qa_source.py', 'arena_questions.py', 'arena_snapshot.py', 'asgi_server.py', 'assets.py', 'backups.py', 'boss_bank.py', 'boss_common.py', 'boss_core.py', 'boss_decks.py', 'boss_events.py', 'boss_import.py', 'bunny_stream.py', 'capacity_jobs.py', 'capacity_worker.py', 'cdnc_answers.py', 'cdnc_assembly.py', 'cdnc_bank.py', 'cdnc_combined.py', 'cdnc_school.py', 'cdnc_semantics.py', 'cdnc_variants.py', 'class_records.py', 'clean_library.py', 'clock_batch.py', 'content.py', 'content_batch_qa.py', 'content_batch_study.py', 'content_metadata.py', 'content_retirement.py', 'context_skinning.py', 'curriculum_samples.py', 'database.py', 'database_concurrency.py', 'demo_seed.py', 'deployment_state.py', 'dictionary_videos.py', 'durable_writes.py', 'entitlement_issue.py', 'entitlement_ledger.py', 'entitlement_reconciliation.py', 'exam_commerce.py', 'family_accounts.py', 'family_cart.py', 'family_catalogue.py', 'family_features.py', 'family_google.py', 'family_order_reads.py', 'family_personal.py', 'family_referrals.py', 'free_vip_pilot.py', 'game_bank_cache.py', 'game_claims.py', 'game_limits.py', 'game_live.py', 'game_presence.py', 'game_read_pool.py', 'geometry_pilot.py', 'group_game_bots.py', 'group_games.py', 'group_games_qa.py', 'group_question_snapshots.py', 'group_snapshot.py', 'history_projection.py', 'knowledge_catalogue.py', 'learning_catalogue.py', 'learning_identity.py', 'learning_insights.py', 'learning_journey.py', 'learning_update.py', 'lesson_library.py', 'lesson_resources.py', 'local_pilot.py', 'local_test_games.py', 'mail_admin.py', 'mail_delivery.py', 'mail_reports.py', 'mail_webhook.py', 'mascot_ranks.py', 'mascot_unlocks.py', 'mcq_import.py', 'mcq_preview.py', 'member_bank_import.py', 'member_entitlements.py', 'member_exports.py', 'membership.py', 'membership_policy.py', 'native_journey_projection.py', 'nickname_policy.py', 'notifications.py', 'official_paper_access.py', 'payments.py', 'platform_api.py', 'practice_ai.py', 'practice_assessment.py', 'practice_bootstrap.py', 'practice_catalogue.py', 'practice_exam_read.py', 'practice_export.py', 'practice_export_api.py', 'practice_export_check.py', 'practice_exports.py', 'practice_focus.py', 'practice_history.py', 'practice_inventory_cache.py', 'practice_options.py', 'practice_pdf.py', 'practice_preparation.py', 'practice_progress.py', 'practice_projector.py', 'practice_review.py', 'practice_schools.py', 'practice_sessions.py', 'practice_submission.py', 'practice_topics.py', 'practice_wallet_quote.py', 'premium_content.py', 'process_pool_recovery.py', 'public_article_progress.py', 'public_metadata.py', 'purchased_credits.py', 'qa_study.py', 'question_access.py', 'question_annotations.py', 'question_bank.py', 'question_feedback.py', 'read_memo.py', 'referral_support.py', 'rich_content.py', 'schema_capabilities.py', 'school_catalogue.py', 'school_essay_uploads.py', 'school_exams.py', 'school_native_text.py', 'school_scratchpads.py', 'school_solution_pdf.py', 'scratchpads.py', 'server.py', 'sgk_editorial.py', 'sgk_free_bank.py', 'sgk_lesson_links.py', 'sgk_lesson_supplements.py', 'sgk_reading.py', 'sgk_source_corrections.py', 'signup_trials.py', 'site_visibility.py', 'solution_presentation.py', 'sql_worker.py', 'staff_admin.py', 'staff_api.py', 'staged_exports.py', 'student_skill_summary.py', 'study_retake.py', 'subscription_reversals.py', 'subscription_sources.py', 'subscriptions.py', 'svg_pdf.py', 'system_settings.py', 'transaction_memo.py', 'trial_experience.py', 'tuition.py', 'typed_wallet_study.py', 'video_exercises.py', 'wallet_essay_uploads.py', 'wallet_maintenance.py', 'wallet_qa.py', 'wallet_study.py', 'website_legal.py', 'website_support.py', 'weekly_reports.py', 'weekly_reports_mail.py', 'zoom_classroom.py')

BACKEND_MODULES += ('sql_metrics.py',)
MODULES += ('sql_meter.py',)
MODULES += ('cursor_stats.mjs',)
BACKEND_MODULES += ('question_source_batch.py',)
BACKEND_MODULES += ('exam_summary_batch.py',)
BACKEND_MODULES += ('schema_registry.py',)
BACKEND_MODULES += ('export_selection_index.py',)
BACKEND_MODULES += ('school_preparation.py',)
BACKEND_MODULES += ('school_paper_pool.py',)
BACKEND_MODULES += ('export_receipt.py',)
BACKEND_MODULES += ('history_index.py',)
MODULES += ('history_release.py',)
BACKEND_MODULES += ('group_game_results.py',)
MODULES += ('game_results_release.py',)
BACKEND_MODULES += ('journey_projection.py','journey_aggregate.py','journey_source_work.py','journey_event_index.py','journey_main_index.py')
BACKEND_MODULES += ('journey_compatibility.py',)
BACKEND_MODULES += ('arena_candidate_reads.py',)
BACKEND_MODULES += ('progress_reads.py',)
MODULES += ('journey_release.py',)

MODULES += ('arena_journal.py','request_policy.py')
MODULES += ('content_release.py','cdnc_public_intake.py')
BACKEND_MODULES += ('cdnc_intake.py','cdnc_review.py')
BACKEND_MODULES += ('sql_commands.py',)
BACKEND_MODULES += ('game_transport.py',)

BACKEND_MODULES += ('practice_ai_status.py',)


BACKEND_MODULES += ('boss_board.py','boss_state.py')


BACKEND_MODULES += ('background_workers.py',)
BACKEND_MODULES += ('bulk_sql.py','boss_rewards_batch.py','question_feedback_batch.py')
BACKEND_MODULES += ('school_read.py',)

# Shared canonical core used by the Native and Worker release. These helpers
# are imported lazily by the current scorer and process adapters.
BACKEND_MODULES += ('matrix_scoring.py', 'native_process_metrics.py')
BACKEND_MODULES += ('youtube_lessons.py',)
BACKEND_MODULES += ('lesson_content.py',)

BACKEND_MODULES += ('api_errors.py','game_engine_api.py','room_protocol.py','room_store.py','room_engine.py','room_directory.py','room_listing.py','room_admission.py','room_authority.py','room_settlement.py','room_blueprints.py','room_control.py','room_requests.py')
BACKEND_MODULES += ('bot_checkpoint.py','room_receipts.py')
BACKEND_MODULES += ('room_boss_accounts.py',)
BACKEND_MODULES += ('boss_packets.py',)


def vendor_sdk():
    distribution = importlib.metadata.distribution('workers-runtime-sdk')
    if distribution.version != '1.9.6':
        raise ValueError('Install workers-runtime-sdk==1.9.6 for reproducible packaging')
    destination = ROOT / 'cloudflare' / 'python_modules'
    destination.mkdir(exist_ok=True)
    for item in distribution.files:
        if item.parts[0] == 'workers' or item.name.startswith('_workers_sdk') and item.suffix == '.py':
            if item.suffix == '.pyc' or '__pycache__' in item.parts:
                continue
            target = destination / item
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(distribution.locate_file(item), target)


def vendor_crypto():
    """Verified Pyodide wheel: compiled PBKDF2, no network or unpinned install."""
    wheel = ROOT / 'cloudflare/vendor/pycryptodome-3.23.0.wasm.whl'
    expected = '33e595030bf16622b5afc467cac5504ae91f5529c236e99e8a0ac2b4c0b90f14'
    if hashlib.sha256(wheel.read_bytes()).hexdigest() != expected:
        raise ValueError('Pinned crypto WASM wheel checksum mismatch')
    destination = ROOT / 'cloudflare/python_modules'
    with zipfile.ZipFile(wheel) as archive:
        for entry in archive.infolist():
            if entry.filename.startswith('Crypto/') and not entry.is_dir():
                target = destination / entry.filename
                if not target.resolve().is_relative_to(destination.resolve()):
                    raise ValueError('Invalid wheel path')
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(entry))


def vendor_locked_packages():
    """Use the reviewed WASM lock without invoking local platform installers."""
    lock=tomllib.loads((ROOT/'cloudflare/pylock.toml').read_text(encoding='utf-8'))
    cache=ROOT/'work/python-worker-wheels';cache.mkdir(parents=True,exist_ok=True)
    destination=ROOT/'cloudflare/python_modules';destination.mkdir(exist_ok=True)
    for package in lock['packages']:
        if 'archive' in package:
            entry=package['archive'];wheel=ROOT/'cloudflare'/entry['path']
        else:
            choices=package['wheels']
            entry=next((v for v in choices if v['url'].endswith('-py3-none-any.whl')),choices[0])
            parsed=urlsplit(entry['url'])
            if parsed.scheme!='https' or parsed.hostname not in ('files.pythonhosted.org','cdn.jsdelivr.net'):
                raise ValueError('Unapproved wheel host')
            wheel=cache/Path(parsed.path).name
            if not wheel.exists():
                with urlopen(entry['url'],timeout=60) as response:data=response.read(32*1024*1024+1)
                if len(data)>32*1024*1024:raise ValueError('Wheel exceeds bound')
                if hashlib.sha256(data).hexdigest()!=entry['hashes']['sha256']:raise ValueError('Wheel checksum mismatch')
                wheel.write_bytes(data)
        if hashlib.sha256(wheel.read_bytes()).hexdigest()!=entry['hashes']['sha256']:raise ValueError('Locked wheel checksum mismatch')
        with zipfile.ZipFile(wheel) as archive:
            for entry in archive.infolist():
                if entry.is_dir() or entry.filename.endswith('.pyc'):continue
                target=destination/entry.filename
                if not target.resolve().is_relative_to(destination.resolve()):raise ValueError('Invalid package path')
                target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(archive.read(entry))
    (destination/'pyvenv.cfg').touch()


def verify_learning_seal():
    seal=json.loads((ROOT/'cloudflare/learning-source-seal.json').read_text(encoding='utf-8'))
    if seal.get('containsAccounts') is not False or seal.get('containsSessions') is not False:
        raise ValueError('Account-free learning artifact proof required')
    for row in seal['files']:
        path=ROOT/row['path']
        if not path.resolve().is_relative_to(ROOT.resolve()):raise ValueError('Invalid sealed input path')
        data=path.read_bytes()
        if len(data)!=row['bytes'] or hashlib.sha256(data).hexdigest()!=row['sha256']:
            raise ValueError('Private learning source changed; regenerate and review release seal')


def trim_vendor():
    """Exclude unused package demos, bundled fonts and unrelated crypto APIs.

    The app embeds its own licensed DejaVu fonts. Password derivation retains
    the pinned native KDF/Hash/Cipher/Random/Util implementation and its tests.
    """
    target=(ROOT/'cloudflare/python_modules').resolve()
    if not target.is_relative_to(ROOT.resolve()):raise ValueError('Invalid vendor root')
    directories=['lxml','svglib','cssselect2','tinycss2','webencodings','Crypto/PublicKey','Crypto/Signature','Crypto/IO','Crypto/SelfTest','Crypto/Math',
                 'reportlab/fonts','reportlab/graphics/samples','reportlab/graphics/charts',
                 'reportlab/graphics/barcode','lxml/html','lxml/includes']
    for name in directories:
        path=(target/name).resolve()
        if not path.is_relative_to(target):raise ValueError('Invalid prune path')
        if path.exists():shutil.rmtree(path)
    patterns={'PIL':('_imagingft*','_imagingmath*','_imagingmorph*','_imagingtk*'),
              'lxml':('objectify*.so','builder*.so','sax*.so')}
    for package,globs in patterns.items():
        for glob in globs:
            for path in (target/package).glob(glob):
                if not path.resolve().is_relative_to(target):raise ValueError('Invalid prune file')
                path.unlink()


def build(include_sdk=False):
    if include_sdk:
        vendor_sdk()
    vendor_crypto()
    vendor_locked_packages()
    trim_vendor()
    if TARGET.exists():
        if TARGET.resolve() != (ROOT / 'cloudflare' / 'runtime').absolute():
            raise ValueError('Unexpected runtime build target')
        shutil.rmtree(TARGET)
    TARGET.mkdir(parents=True, exist_ok=True)
    for name in MODULES:
        shutil.copy2(ROOT / 'cloudflare' / name, TARGET / name)
    backend = TARGET / 'backend'
    backend.mkdir(exist_ok=True)
    for name in BACKEND_MODULES:
        shutil.copy2(ROOT / 'backend' / name, backend / name)
    shutil.copy2(ROOT / 'backend/youtube-lesson-catalogue.json', backend / 'youtube-lesson-catalogue.json')
    shutil.copy2(ROOT / 'backend/lesson-content-v1.json', backend / 'lesson-content-v1.json')
    for name in ('schema-relations.json', 'learning-catalog.json', 'nickname-policy.json', 'trial-content.json', 'learning-skill-catalogue.json', 'cdnc-blueprints.json', 'cdnc-response-variants.json', 'cdnc-rubrics.json', 'cdnc-school-topic-policy.json', 'practice-topic-groups.json', 'sgk-lesson-links-v1.json', 'sgk-lesson-supplement-v1.json','signup-trial-pool.json'):
        if name == 'sgk-lesson-supplement-v1.json' and not (ROOT / 'backend' / name).exists():
            continue  # Private package is required and checked by release QA.
        shutil.copy2(ROOT / 'backend' / name, backend / name)
    private = ROOT/'backend/curriculum-samples.json'
    if private.exists():
        expected=json.loads((ROOT/'cloudflare/release-data-manifest.json').read_text(encoding='utf-8'))['packageHash']
        canonical=json.dumps(json.loads(private.read_text(encoding='utf-8')),ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
        if hashlib.sha256(canonical).hexdigest()!=expected:raise ValueError('Private curriculum identity changed')
        shutil.copy2(private,backend/private.name)
    (backend / 'migrations').mkdir(exist_ok=True)
    for path in (ROOT / 'backend' / 'migrations').glob('*.sql'):
        shutil.copy2(path, backend / 'migrations' / path.name)
    for name in ('learning-names.json',):
        shutil.copy2(ROOT / 'cloudflare' / name, TARGET / name)
    source=ROOT/'cloudflare/release-content.json'
    if source.exists():
        manifest=json.loads((ROOT/'cloudflare/release-data-manifest.json').read_text(encoding='utf-8'))
        if hashlib.sha256(source.read_bytes()).hexdigest()!=manifest['learningSourceSha256']:raise ValueError('Release lesson source changed')
        shutil.copy2(source,TARGET/source.name)
    if (ROOT/'cloudflare/learning-seed.sql').exists():
        verify_learning_seal()
        shutil.copy2(ROOT/'cloudflare/learning-seed.sql',TARGET/'learning-seed.sql')
        for name in ('pilot-inputs','restructure-inputs'):
            shutil.copytree(ROOT/name,TARGET/name)
    else:
        print('Private learning inputs absent: base-runtime CI only; native release requires private-data QA.')
    for name in ('clean-source-manifest.json','core-manifest.json','delta-manifest.json','content-release-manifest.json','cdnc-sync-manifest.json','cdnc-review-manifest.json','cdnc-paid-budget.json'):
        source=ROOT/'cloudflare'/name
        if source.exists():shutil.copy2(source,TARGET/name)
    school=backend/'school-exam-data';school.mkdir(exist_ok=True)
    for source in (ROOT/'backend/school-exam-data').glob('*.json'):
        if source.name not in ('catalogue-all.json','papers.json'):shutil.copy2(source,school/source.name)
    (TARGET / 'frontend').mkdir(exist_ok=True)
    video=ROOT/'backend/.dictionary-video-local/catalogue.json'
    if video.exists():
        (backend/'.dictionary-video-local').mkdir(exist_ok=True)
        shutil.copy2(video,backend/'.dictionary-video-local/catalogue.json')
    shutil.copytree(ROOT/'frontend/legal',TARGET/'frontend/legal')
    shutil.copytree(ROOT / 'frontend/print-art',TARGET / 'frontend/print-art')
    for source in (ROOT/'cloudflare/vendor/print-art').glob('*'):
        if source.suffix in ('.ttf','.png'):shutil.copy2(source,TARGET/'frontend/print-art'/source.name)
    shutil.copy2(ROOT / 'frontend/5bmath-logo.svg',TARGET / 'frontend/5bmath-logo.svg')
    shutil.copy2(ROOT / 'frontend' / 'demo-rectangle.svg', TARGET / 'frontend' / 'demo-rectangle.svg')
    print(f'Worker runtime staged: {TARGET}')



# Request lifecycle and authenticated small draft beacons.
BACKEND_MODULES += ('presence.py','draft_beacon.py','signup_trial_pool.py','admin_account_wallets.py')
MODULES += ('game_stream.py',)
BACKEND_MODULES += ('public_cache.py',)



MODULES += ('cdnc_paid_finish.py','cdnc_catalogue_cache.py')

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--vendor-sdk', action='store_true', help='Stage the pinned SDK installed in this Python environment')
    build(parser.parse_args().vendor_sdk)
