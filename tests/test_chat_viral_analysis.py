from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend_app.common.database import connect, ensure_core_tables
from backend_app.common.tool_gateway import ToolExecutionContext, ToolExecutionGateway, execution_context
from backend_app.agent.tool_registry import ToolRegistry
from backend_app.modules.benchmark import repository as videos
from backend_app.modules.benchmark.analysis import is_douyin_analysis_stale
from backend_app.modules.chat import repository as chats
from backend_app.modules.chat.service import ChatService
from backend_app.modules.chat.viral_analysis import ViralAnalysisService
from backend_app.agent.strategies.tool_loop import ToolLoopExecutionStrategy


class Queue:
    def __init__(self):
        self.calls = []

    def submit(self, fn, *args):
        self.calls.append((fn, args))

    def finish(self):
        while self.calls:
            fn, args = self.calls.pop(0)
            fn(*args)


@pytest.fixture
def setup(tmp_path):
    db = tmp_path / 'database.db'
    ensure_core_tables(db)
    videos.ensure_tables(db)
    chats.ensure_tables(db)
    cid = chats.create_conversation(db)['id']
    with connect(db) as conn:
        conn.execute("INSERT INTO douyin_benchmark_accounts(id,homepage_url,nickname) VALUES (1,'https://www.douyin.com/user/a','作者甲')")
        for i, title, likes in [(1, '作品一', '100'), (2, '作品二', '2万'), (3, '作品二', None)]:
            conn.execute('INSERT INTO douyin_benchmark_videos(id,account_id,video_url,title,like_count) VALUES (?,1,?,?,?)',
                         (i, f'https://www.douyin.com/video/{100+i}', title, likes))
    media = Mock()
    media.get_idea_radar_transcript.return_value = {'cleaned_transcript': '真实正文第一句话。后续论证和结尾。'}
    media.clean_transcript_text.side_effect = lambda text: text.strip()
    media.transcribe_idea_radar_media.return_value = ({'text': '转写的真实正文', 'segments': []}, 'mock-whisper')
    runtime = Mock()
    result = {'summary': '正文分析', 'hook': '真实正文第一句话', 'core_viewpoint': '观点',
              'pain_points': ['痛点'], 'viral_points': ['假设'], 'reusable_points': ['结构'],
              'script_suggestions': ['建议'], 'keywords': ['正文'],
              'structure': [{'label': '开头', 'content': '引入'}]}
    runtime.run_structured.return_value = result
    runtime.get_run.return_value = {'status': 'succeeded', 'output': {'content': '后台处理中'}}
    runtime.get_events.return_value = []
    gateway = ToolExecutionGateway()
    gateway.register('collect_douyin_account', 'collect', {'type': 'object'}, lambda: None, entitlement='benchmarkCollect')
    registry = ToolRegistry(gateway)
    service = ViralAnalysisService(db, media, lambda: runtime, gateway, lambda: None)
    service.register(registry)
    service.executor.shutdown()
    service.executor = Queue()
    message = chats.add_message(db, cid, 'assistant', status='running')
    chats.update_message(db, message, status='running', content='', run_id='run-1')
    token = execution_context.set(ToolExecutionContext(source='agent', run_id='run-1', actor_id=cid))
    yield SimpleNamespace(db=db, cid=cid, service=service, media=media, runtime=runtime,
                          registry=registry, gateway=gateway, root=tmp_path, message=message)
    execution_context.reset(token)


def call(env, **kwargs):
    return env.registry.execute('analyze_viral_video', kwargs)


def test_title_analysis_saved_and_automatically_delivered(setup):
    s = setup
    assert call(s, title='作品一')['status'] == 'running'
    chat = ChatService(s.db, s.root, lambda: s.runtime, s.gateway, s.service)
    try:
        assert chat.get_messages(s.cid)[-1]['status'] == 'running'
        s.service.executor.finish()
        message = chat.get_messages(s.cid)[-1]
        assert message['status'] == 'succeeded'
        assert '正文分析' in message['content']
        assert '[作品一](https://www.douyin.com/video/101)' in message['content']
        s.media.download_douyin_video.assert_not_called()
        assert '真实正文第一句话' in s.runtime.run_structured.call_args.args[1]
        analysis = videos.get_analysis(s.db, 1)
        assert analysis['analysis_type'] == 'transcript'
        assert not is_douyin_analysis_stale(analysis, videos.get_video(s.db, 1))
        # Reopening the conversation needs neither a live worker nor another model call.
        assert chat.get_messages(s.cid)[-1]['content'] == message['content']
    finally:
        chat.executor.shutdown()


def test_ambiguous_titles_and_missing_work_return_readable_choices(setup):
    result = call(setup, title='作品二')
    assert result['status'] == 'needs_selection'
    assert len(result['items']) == 2
    assert all('id' not in item and item['author'] == '作者甲' for item in result['items'])
    assert not setup.service.executor.calls
    assert call(setup, title='不存在')['items'] == []


def test_highest_likes_uses_known_sample_and_ties_need_selection(setup):
    call(setup, author='作者甲', highest_likes=True)
    job = setup.service.for_run('run-1')[0]
    assert job['video_id'] == 2
    assert '1 条缺少' in job['content']
    with connect(setup.db) as conn:
        conn.execute("UPDATE douyin_benchmark_videos SET like_count='2万' WHERE id=3")
    assert call(setup, author='作者甲', highest_likes=True)['status'] == 'needs_selection'


def test_reference_uses_actual_reply_order_and_survives_reload(setup):
    chats.add_message(setup.db, setup.cid, 'assistant',
        '1. [作品二](https://www.douyin.com/video/102)\n2. [作品一](https://www.douyin.com/video/101)')
    call(setup, reference_index=2)
    assert setup.service.for_run('run-1')[0]['video_id'] == 1
    with pytest.raises(ValueError, match='定位'):
        call(setup, reference_index=3)


def test_duplicate_and_completed_results_reused_but_force_reanalyses(setup):
    call(setup, url='复制打开抖音 https://www.douyin.com/video/101 分享给你')
    call(setup, title='作品一')
    assert len(setup.service.executor.calls) == 1
    setup.service.executor.finish()
    assert call(setup, title='作品一')['status'] == 'succeeded'
    assert not setup.service.executor.calls
    call(setup, title='作品一', force=True)
    assert len(setup.service.executor.calls) == 1


@pytest.mark.parametrize('url', ['https://douyin.com.evil.test/video/1', 'https://user@douyin.com/video/1',
                                 'https://www.douyin.com/user/a'])
def test_reject_invalid_or_profile_links(setup, url):
    with pytest.raises(ValueError):
        call(setup, url=url)


def test_short_link_imports_only_one_work_then_uses_real_transcript(setup, monkeypatch):
    from backend_app.modules.chat import viral_analysis as module
    inspected = []

    async def inspect(url, cookie_file=None):
        inspected.append(url)
        return {'kind': 'video', 'profile': {'homepage_url': 'https://www.douyin.com/user/a',
            'nickname': '作者甲', 'videos': [{'video_url': 'https://www.douyin.com/video/104', 'title': '新作品'}]}}

    monkeypatch.setattr(module, 'inspect_shared_link', inspect)
    call(setup, url='复制 https://v.douyin.com/short/，')
    assert not inspected  # Import/network work happens off the model thread.
    setup.service.executor.finish()
    job = setup.service.for_run('run-1')[0]
    assert job['status'] == 'succeeded'
    assert inspected == ['https://v.douyin.com/short/']
    assert len(setup.service._rows()) == 4


def test_transcription_download_and_failure_never_falls_back_to_title(setup, monkeypatch):
    from backend_app.modules.chat import viral_analysis as module
    setup.media.get_idea_radar_transcript.return_value = None
    monkeypatch.setattr(module, 'require_download_directory', lambda db: setup.root)
    call(setup, title='作品一')
    setup.service.executor.finish()
    assert setup.service.for_run('run-1')[0]['status'] == 'succeeded'
    setup.media.update_idea_radar_transcript.assert_called_once()
    assert '转写的真实正文' in setup.runtime.run_structured.call_args.args[1]
    setup.media.transcribe_idea_radar_media.side_effect = RuntimeError('转写不可用')
    call(setup, title='作品一', force=True)
    setup.service.executor.finish()
    assert setup.service.for_run('run-1')[-1]['status'] == 'failed'
    assert '转写不可用' in setup.service.for_run('run-1')[-1]['content']
    assert setup.runtime.run_structured.call_count == 1


def test_model_invalid_json_does_not_save_success(setup):
    setup.runtime.run_structured.return_value = {'summary': '缺字段'}
    call(setup, title='作品一')
    setup.service.executor.finish()
    assert setup.service.for_run('run-1')[0]['status'] == 'failed'
    assert videos.get_analysis(setup.db, 1) is None


def test_cancel_prevents_late_model_save(setup):
    call(setup, title='作品一')

    def model(*args):
        setup.service.cancel_run('run-1')
        return {'summary': 'x', 'hook': 'x', 'core_viewpoint': 'x', 'pain_points': [],
                'viral_points': [], 'reusable_points': [], 'script_suggestions': [], 'keywords': [], 'structure': []}

    setup.runtime.run_structured.side_effect = model
    setup.service.executor.finish()
    assert not setup.service.for_run('run-1')
    assert videos.get_analysis(setup.db, 1) is None


def test_restart_marks_jobs_interrupted(setup):
    call(setup, title='作品一')
    restarted = ViralAnalysisService(setup.db, setup.media, lambda: setup.runtime, setup.gateway, lambda: None)
    try:
        assert restarted.for_run('run-1')[0]['status'] == 'failed'
        assert '中断' in restarted.for_run('run-1')[0]['content']
    finally:
        restarted.executor.shutdown()


def test_permission_checked_before_start_and_again_in_worker(setup):
    setup.gateway.authorize = Mock(side_effect=ValueError('权限拒绝'))
    with pytest.raises(ValueError, match='权限拒绝'):
        call(setup, title='作品一')
    assert not setup.service.executor.calls
    setup.gateway.authorize = None
    call(setup, title='作品一')
    setup.gateway.authorize = Mock(side_effect=ValueError('权限已过期'))
    setup.service.executor.finish()
    assert setup.service.for_run('run-1')[0]['status'] == 'failed'
    setup.runtime.run_structured.assert_not_called()


def test_model_loop_hands_pending_task_to_chat_without_polling(setup):
    adapter = Mock()
    adapter.complete.return_value = {'tool_calls': [{'id': 'call-1', 'function': {
        'name': 'analyze_viral_video', 'arguments': '{"title":"作品一"}'}}]}
    result = ToolLoopExecutionStrategy().execute(adapter, '拆作品一', setup.registry, system_prompt='test')
    assert '自动展示' in result['content']
    assert adapter.complete.call_count == 1


def test_late_tool_call_cannot_start_after_cancellation(setup):
    setup.service.cancel_run('run-1')
    with pytest.raises(ValueError, match='停止'):
        call(setup, title='作品一')
    assert not setup.service.executor.calls


def test_shared_job_cancellation_does_not_cancel_another_conversation(setup):
    call(setup, title='作品一')
    token = execution_context.set(ToolExecutionContext(source='agent', run_id='run-2', actor_id='other-conversation'))
    try:
        call(setup, title='作品一')
    finally:
        execution_context.reset(token)
    setup.service.cancel_run('run-1')
    setup.service.executor.finish()
    assert not setup.service.for_run('run-1')
    assert setup.service.for_run('run-2')[0]['status'] == 'succeeded'


def test_download_and_model_failures_remain_visible(setup, monkeypatch):
    from backend_app.modules.chat import viral_analysis as module
    setup.media.get_idea_radar_transcript.return_value = None
    monkeypatch.setattr(module, 'require_download_directory', lambda db: setup.root)
    setup.media.download_douyin_video.side_effect = RuntimeError('下载失败')
    call(setup, title='作品一')
    setup.service.executor.finish()
    assert '下载失败' in setup.service.for_run('run-1')[0]['content']
    setup.runtime.run_structured.assert_not_called()
    assert videos.get_analysis(setup.db, 1) is None


def test_non_e_download_root_is_rejected_before_downloading(setup, monkeypatch):
    from backend_app.modules.chat import viral_analysis as module
    setup.media.get_idea_radar_transcript.return_value = None
    monkeypatch.setattr(module, 'require_download_directory', lambda db: 'C:/Windows')
    call(setup, title='作品一')
    setup.service.executor.finish()
    assert 'E 盘' in setup.service.for_run('run-1')[0]['content']
    setup.media.download_douyin_video.assert_not_called()


def test_short_link_to_profile_fails_without_import(setup, monkeypatch):
    from backend_app.modules.chat import viral_analysis as module

    async def profile(*args, **kwargs):
        return {'kind': 'profile', 'homepage_url': 'https://www.douyin.com/user/a'}

    monkeypatch.setattr(module, 'inspect_shared_link', profile)
    call(setup, url='https://v.douyin.com/short/')
    setup.service.executor.finish()
    assert '单条视频' in setup.service.for_run('run-1')[0]['content']
    assert len(setup.service._rows()) == 3


def test_short_link_reuses_existing_video_job(setup, monkeypatch):
    from backend_app.modules.chat import viral_analysis as module
    call(setup, title='作品一')

    async def inspect(*args, **kwargs):
        return {'kind': 'video', 'profile': {'homepage_url': 'https://www.douyin.com/user/a',
            'nickname': '作者甲', 'videos': [{'video_url': 'https://www.douyin.com/video/101', 'title': '作品一'}]}}

    monkeypatch.setattr(module, 'inspect_shared_link', inspect)
    token = execution_context.set(ToolExecutionContext(source='agent', run_id='run-2', actor_id=setup.cid))
    try:
        call(setup, url='https://v.douyin.com/short/')
    finally:
        execution_context.reset(token)
    setup.service.executor.finish()
    assert setup.runtime.run_structured.call_count == 1
    assert setup.service.for_run('run-1')[0]['id'] == setup.service.for_run('run-2')[0]['id']


def test_model_service_failure_is_reported_without_metadata_fallback(setup):
    setup.runtime.run_structured.side_effect = RuntimeError('模型服务不可用')
    call(setup, title='作品一')
    setup.service.executor.finish()
    job = setup.service.for_run('run-1')[0]
    assert job['status'] == 'failed'
    assert '模型服务不可用' in job['content']
    assert 'https://www.douyin.com/video/101' in job['content']
    assert videos.get_analysis(setup.db, 1) is None


def test_codex_structured_temp_files_stay_on_e_drive(tmp_path, monkeypatch):
    from backend_app.agent import structured_runner as runner
    from pathlib import Path
    roots = []
    monkeypatch.setattr(runner, 'resolve_executable', lambda *args: 'codex')

    def run(command, **kwargs):
        output = Path(command[command.index('--output-last-message') + 1])
        roots.append(output.parent)
        assert output.drive.lower() == 'e:'
        output.write_text('{"summary":"ok"}', encoding='utf-8')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(runner.subprocess, 'run', run)
    assert runner.run_codex_cli_structured('test', {}, base_dir=tmp_path,
        codex_cmd='codex', codex_model='test') == {'summary': 'ok'}
    assert roots[0].parent == tmp_path / '.sau-cache' / 'agent-codex'
    assert not roots[0].exists()


def test_reused_report_retains_current_selection_scope(setup):
    call(setup, title='作品二', author='作者甲', highest_likes=True)
    setup.service.executor.finish()
    token = execution_context.set(ToolExecutionContext(source='agent', run_id='run-2', actor_id=setup.cid))
    try:
        call(setup, author='作者甲', highest_likes=True, sample_size=2)
    finally:
        execution_context.reset(token)
    assert '最近 2 条' in setup.service.for_run('run-2')[0]['selection_scope']


def test_read_original_returns_saved_transcript_not_summary(setup):
    setup.media.get_idea_radar_transcript.return_value = {
        'raw_transcript': '原始转写有错自', 'cleaned_transcript': '清洗后的正文'}
    result = call(setup, title='作品一', action='read_transcript')
    assert result['transcript'] == '原始转写有错自'
    assert result['basis'] == 'audio_transcript'
    assert '不是作者提供' in result['message']
    assert not setup.service.executor.calls
    setup.runtime.run_structured.assert_not_called()


def test_read_original_can_transcribe_without_running_analysis(setup, monkeypatch):
    from backend_app.modules.chat import viral_analysis as module
    setup.media.get_idea_radar_transcript.return_value = None
    monkeypatch.setattr(module, 'require_download_directory', lambda db: setup.root)
    assert call(setup, title='作品一', action='read_transcript')['delivery'] == 'chat_background'
    setup.service.executor.finish()
    job = setup.service.for_run('run-1')[0]
    assert job['status'] == 'succeeded'
    assert '转写的真实正文' in job['content']
    setup.runtime.run_structured.assert_not_called()
    assert videos.get_analysis(setup.db, 1) is None


def test_analysis_report_includes_actual_original(setup):
    setup.media.get_idea_radar_transcript.return_value = {
        'raw_transcript': '口播原始转写', 'cleaned_transcript': '清洗后的正文'}
    call(setup, title='作品一')
    setup.service.executor.finish()
    content = setup.service.for_run('run-1')[0]['content']
    assert '### 口播转写原文' in content
    assert content.endswith('口播原始转写')
