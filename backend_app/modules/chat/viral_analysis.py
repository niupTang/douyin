"""One Agent capability for selecting, transcribing and analysing a Douyin work."""
import asyncio
import re
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from jsonschema import validate

from backend_app.common.database import connect
from backend_app.common.tool_gateway import execution_context
from backend_app.modules.benchmark import repository as videos
from backend_app.modules.benchmark.analysis import normalize_codex_video_analysis
from backend_app.modules.benchmark.prompts import build_video_analysis_prompt
from backend_app.modules.benchmark.schemas import video_analysis_schema
from backend_app.modules.benchmark.video_import import extract_link, inspect_shared_link, video_identity
from backend_app.modules.browser_settings.service import require_download_directory
from backend_app.modules.idea_radar.analysis import parse_metric_number


class ViralAnalysisService:
    def __init__(self, db_path, media, runtime_factory, gateway, latest_cookie):
        self.db_path = db_path
        self.media = media
        self.runtime_factory = runtime_factory
        self.gateway = gateway
        self.latest_cookie = latest_cookie
        self.lock = threading.RLock()
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='viral-analysis')
        with connect(db_path) as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS chat_viral_jobs (
                    id TEXT PRIMARY KEY, target TEXT NOT NULL, status TEXT NOT NULL,
                    stage TEXT NOT NULL, video_id INTEGER, content TEXT NOT NULL DEFAULT '',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS chat_viral_bindings (
                    run_id TEXT NOT NULL, job_id TEXT NOT NULL,
                    selection_scope TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(run_id, job_id)
                );
                CREATE TABLE IF NOT EXISTS chat_viral_cancellations (
                    run_id TEXT PRIMARY KEY
                );
                CREATE INDEX IF NOT EXISTS idx_chat_viral_target ON chat_viral_jobs(target, status);
            ''')
            columns = {row['name'] for row in conn.execute('PRAGMA table_info(chat_viral_bindings)')}
            if 'selection_scope' not in columns:
                conn.execute("ALTER TABLE chat_viral_bindings ADD COLUMN selection_scope TEXT NOT NULL DEFAULT ''")
            conn.execute("UPDATE chat_viral_jobs SET status='failed', content='服务重启，拆解已中断，请重新要求拆解。' WHERE status='running'")

    def register(self, registry):
        registry.register('analyze_viral_video',
            '完整拆爆款：提供抖音分享链接，或对标库标题/作者，或 reference_index 引用最近回复中第几条作品。'
            'highest_likes=true 按账号最近 sample_size 条已采集作品选最高赞。'
            '多候选时返回标题作者链接供用户选择，绝不向用户索要作品 ID。'
            '用户索要口播原文/全文时使用 action=read_transcript，读取真实转写，不能把简介当口播或把改写当原文。'
            '后台自动转写、拆解、保存和交付；running 时只说明正在处理，不循环查询。', {
                'type': 'object', 'properties': {
                    'url': {'type': 'string', 'maxLength': 4000},
                    'title': {'type': 'string', 'maxLength': 500},
                    'author': {'type': 'string', 'maxLength': 200},
                    'reference_index': {'type': 'integer', 'minimum': 1, 'maximum': 50},
                    'highest_likes': {'type': 'boolean'},
                    'sample_size': {'type': 'integer', 'minimum': 1, 'maximum': 200},
                    'force': {'type': 'boolean'},
                    'action': {'type': 'string', 'enum': ['analyze', 'read_transcript']},
                },
            }, self.start, side_effect=True, effect_type='generate', entitlement='aiAnalysis')

    def _authorize(self, context):
        if self.gateway.authorize:
            for name in ('analyze_viral_video', 'collect_douyin_account'):
                tool = self.gateway.get(name)
                if tool is None:
                    raise ValueError('拆解权限配置缺失')
                self.gateway.authorize(tool, context)

    def _rows(self):
        with connect(self.db_path) as conn:
            return [dict(row) for row in conn.execute('''
                SELECT v.*, COALESCE(NULLIF(v.author_name,''), a.nickname, '') AS author,
                    a.last_sync_at FROM douyin_benchmark_videos v
                LEFT JOIN douyin_benchmark_accounts a ON a.id=v.account_id
                ORDER BY v.created_at DESC, v.id DESC''')]

    def _reference(self, conversation_id, index):
        if not conversation_id:
            raise ValueError('无法确定上一组作品，请补充标题或分享链接')
        with connect(self.db_path) as conn:
            rows = conn.execute("SELECT content FROM chat_messages WHERE conversation_id=? AND role='assistant' AND status='succeeded' ORDER BY rowid DESC", (conversation_id,)).fetchall()
        for row in rows:
            links = re.findall(r'\]\((https?://[^\s)]+)\)', row['content'])
            links = [link for link in links if self._is_work_link(link)]
            if links:
                if index > len(links):
                    break
                return links[index - 1]
        raise ValueError('无法可靠定位第几条作品，请补充标题或分享链接')

    @staticmethod
    def _is_work_link(link):
        try:
            return bool(video_identity(extract_link(link)))
        except ValueError:
            return False

    def start(self, url='', title='', author='', reference_index=None,
              highest_likes=False, sample_size=20, force=False, action='analyze'):
        context = execution_context.get()
        if not context.run_id or not context.actor_id:
            raise ValueError('请在聊天中发起爆款拆解')
        self._authorize(context)
        if reference_index and not url:
            url = self._reference(context.actor_id, reference_index)
        rows = self._rows()
        scope = ''
        if url:
            url = extract_link(url)
            identity = video_identity(url)
            if not identity and '/user/' in url:
                raise ValueError('这是账号主页，请补充作品链接或说明要拆哪条作品')
            matches = [row for row in rows if identity and video_identity(row['video_url']) == identity]
            selected = matches[0] if matches else None
        else:
            title, author = title.strip(), author.strip()
            if not title and not author:
                raise ValueError('请提供作品链接、标题、作者或引用刚才的作品')
            matches = [row for row in rows if (not title or title.casefold() in (row['title'] or '').casefold())
                       and (not author or author.casefold() in row['author'].casefold())]
            exact_authors = [row for row in matches if row['author'] == author] if author else []
            matches = exact_authors or matches
            exact = [row for row in matches if row['title'] == title] if title else []
            matches = exact or matches
            if highest_likes:
                if not author:
                    raise ValueError('请说明哪个对标账号')
                if len({row['author_url'] or row['account_id'] or row['author'] for row in matches}) > 1:
                    return self._choices(matches, '匹配到多个账号，请补充作者全名或选择作品')
                matches = matches[:sample_size]
                scope = f'依据已采集的最近 {len(matches)} 条作品，按已知点赞数排序；不代表平台全量排名。'
                known = [row for row in matches if row['like_count'] is not None and re.search(r'\d', str(row['like_count']))]
                scope += f'其中 {len(matches) - len(known)} 条缺少点赞数。最近同步时间：{next((row["last_sync_at"] for row in matches if row["last_sync_at"]), "未知")}。'
                best = max((parse_metric_number(row['like_count']) for row in known), default=None)
                matches = [row for row in known if parse_metric_number(row['like_count']) == best]
            if len(matches) != 1:
                return self._choices(matches, '请选择要拆解的作品' if matches else '对标库中未找到匹配作品，请补充标题、作者或链接')
            selected = matches[0]
        if selected and (selected.get('video_type') == 'note' or '/note/' in selected['video_url']):
            raise ValueError('目前正文拆解仅支持视频，不支持图文作品')
        if selected and action == 'read_transcript' and not force:
            saved = self.media.get_idea_radar_transcript(selected['id']) or {}
            if saved.get('raw_transcript') or saved.get('cleaned_transcript'):
                return {'status': 'succeeded', 'basis': 'audio_transcript',
                        'title': selected['title'], 'video_url': selected['video_url'],
                        'transcript': saved.get('raw_transcript') or saved['cleaned_transcript'],
                        'message': '以下是数据库中实际保存的语音识别转写，可能有错字，不是作者提供的逐字原稿。按原样展示，不要自行润色或根据分析报告补写。'}
        target = f'video:{selected["id"]}' if selected else f'url:{url}'
        if action == 'read_transcript':
            target = 'transcript:' + target
        with self.lock, connect(self.db_path) as conn:
            if conn.execute('SELECT 1 FROM chat_viral_cancellations WHERE run_id=?', (context.run_id,)).fetchone():
                raise InterruptedError('任务已停止，不再启动拆解')
            job = conn.execute("SELECT * FROM chat_viral_jobs WHERE target=? AND (status='running' OR (status='succeeded' AND ?=0)) ORDER BY rowid DESC LIMIT 1", (target, int(force))).fetchone()
            if job is None:
                job_id = uuid.uuid4().hex
                conn.execute("INSERT INTO chat_viral_jobs(id,target,status,stage,video_id,content) VALUES (?,?,'running','正在定位作品',?,?)",
                             (job_id, target, selected['id'] if selected else None, scope))
            else:
                job_id = job['id']
            conn.execute('INSERT OR IGNORE INTO chat_viral_bindings(run_id,job_id,selection_scope) VALUES (?,?,?)', (context.run_id, job_id, scope))
        if job is None:
            self.executor.submit(self._process, job_id, selected, url, scope, context, force, action)
        return {'status': 'running' if job is None else job['status'],
                'delivery': 'chat_background',
                'message': '拆解已接入当前聊天，进度和结果将自动展示，无需查询。', 'scope': scope}

    @staticmethod
    def _choices(rows, message):
        return {'status': 'needs_selection', 'message': message, 'items': [
            {'title': row['title'], 'author': row['author'], 'video_url': row['video_url']}
            for row in rows[:20]]}

    def _update(self, job_id, *, stage=None, content=None, status=None, video_id=None):
        fields = {k: v for k, v in locals().items() if k in {'stage', 'content', 'status', 'video_id'} and v is not None}
        with self.lock, connect(self.db_path) as conn:
            result = conn.execute(f'UPDATE chat_viral_jobs SET {", ".join(key+"=?" for key in fields)} WHERE id=? AND status=\'running\'', (*fields.values(), job_id))
            if not result.rowcount:
                raise InterruptedError('拆解已取消')

    def _process(self, job_id, video, url, scope, context, force, action):
        stage = '定位作品'
        try:
            self._authorize(context)
            if video is None:
                inspected = asyncio.run(inspect_shared_link(url, cookie_file=self.latest_cookie()))
                if inspected['kind'] != 'video':
                    raise ValueError('请提供单条视频链接，而不是账号主页')
                profile = inspected['profile']
                work = profile['videos'][0]
                if '/note/' in work['video_url']:
                    raise ValueError('目前不支持图文拆解，请提供视频链接')
                videos.save_single_video(self.db_path, profile)
                video = next(row for row in self._rows() if row['video_url'] == work['video_url'])
            # Different short links can resolve to the same work. Merge their subscriptions.
            with self.lock, connect(self.db_path) as conn:
                self._assert_running(job_id, conn)
                target = f'video:{video["id"]}'
                if action == 'read_transcript':
                    target = 'transcript:' + target
                other = conn.execute("SELECT id FROM chat_viral_jobs WHERE target=? AND id!=? AND (status='running' OR (status='succeeded' AND ?=0)) ORDER BY rowid DESC LIMIT 1",
                                     (target, job_id, int(force))).fetchone()
                if other:
                    conn.execute('INSERT OR IGNORE INTO chat_viral_bindings(run_id,job_id,selection_scope) SELECT run_id,?,selection_scope FROM chat_viral_bindings WHERE job_id=?', (other['id'], job_id))
                    conn.execute('DELETE FROM chat_viral_bindings WHERE job_id=?', (job_id,))
                    conn.execute("UPDATE chat_viral_jobs SET status='cancelled',stage='已复用相同作品任务' WHERE id=?", (job_id,))
                    return
                conn.execute('UPDATE chat_viral_jobs SET target=? WHERE id=?', (target, job_id))
            self._update(job_id, video_id=video['id'])
            cached = self.media.get_idea_radar_transcript(video['id']) or {}
            transcript = cached.get('cleaned_transcript') or cached.get('raw_transcript') or ''
            original = cached.get('raw_transcript') or transcript
            if not transcript:
                stage = '下载视频'
                root = Path(require_download_directory(self.db_path)).resolve()
                if root.drive.lower() != 'e:':
                    raise ValueError('拆解下载目录必须位于 E 盘，请修改下载目录')
                with tempfile.TemporaryDirectory(prefix='viral-', dir=root) as work_dir:
                    self._update(job_id, stage=stage)
                    path = self.media.download_douyin_video(video['video_url'], Path(work_dir),
                        progress_callback=lambda *args, **kwargs: self._update(job_id, stage='下载视频'))
                    stage = '转写视频正文'
                    self._update(job_id, stage=stage)
                    data, model = self.media.transcribe_idea_radar_media(path,
                        progress_callback=lambda *args, **kwargs: self._update(job_id, stage='转写视频正文'))
                transcript = self.media.clean_transcript_text(data.get('text') or '')
                original = data.get('text') or transcript
                if not transcript:
                    raise ValueError('未识别到有效正文，不能用标题代替视频正文拆解')
                self._update(job_id, stage='保存正文')
                self.media.update_idea_radar_transcript(video['id'], cleaned_transcript=transcript,
                    raw_transcript=data.get('text'), segments=data.get('segments') or [], model=model,
                    analysis_basis='transcript')
            if action == 'read_transcript':
                self._authorize(context)
                self._update(job_id, status='succeeded', stage='正文转写已获取',
                    content=f'## [{self._title(video)}]({video["video_url"]})\n\n'
                    '以下为实际保存的语音识别转写，可能有错字，不是作者提供的逐字原稿。\n\n' + original)
                return
            stage = '分析正文'
            self._update(job_id, stage=stage)
            schema = video_analysis_schema()
            prompt = build_video_analysis_prompt(video, transcript, {'transcript': transcript, 'basis': 'audio_transcript'})
            prompt += '\n本次 source_text 是真实音频转写，可据此分析口播和正文结构。没有视频画面或逐句时间戳，不得编造首帧、剪辑或精确时间；前两秒结论标注为假设。'
            result = self.runtime_factory().run_structured('viralAnalysis', prompt, schema)
            validate(result, schema)
            analysis = normalize_codex_video_analysis({**video, 'title': transcript}, result)
            analysis['analysis_type'] = 'transcript'
            analysis['raw_analysis']['basis'] = 'audio_transcript'
            self._authorize(context)
            with self.lock:
                self._update(job_id, stage='保存分析')
                videos.save_analysis(self.db_path, video['id'], analysis)
                self._update(job_id, status='succeeded', stage='拆解完成',
                             content=self._render(video, result, '') + '\n\n### 口播转写原文\n\n'
                                     '以下为语音识别结果，可能有错字，不是作者提供的逐字原稿。\n\n' + original)
        except InterruptedError:
            pass
        except Exception as exc:
            from backend_app.modules.runtime_logs.service import redact_text
            try:
                source = f'[{self._title(video)}]({video["video_url"]})\n\n' if video else ''
                self._update(job_id, status='failed', content=f'{source}{stage}失败：{redact_text(exc)}\n请修复提示的问题后，说“重新拆解这条作品”重试。')
            except InterruptedError:
                pass

    @staticmethod
    def _title(video):
        return (video.get('title') or '作品').replace('[', '［').replace(']', '］')

    @classmethod
    def _render(cls, video, result, scope):
        title = cls._title(video)
        lines = [f'## [{title}]({video["video_url"]})', f'作者：{video.get("author") or "未知"}',
                 '分析依据：真实音频转写及采集元数据；未分析画面、评论或留存曲线。', scope]
        for key, label in [('summary', '总结'), ('hook', '开头钩子'), ('core_viewpoint', '核心观点'),
                           ('pain_points', '受众痛点'), ('structure', '叙事结构'), ('viral_points', '爆点机制与假设'),
                           ('reusable_points', '可迁移方法'), ('script_suggestions', '改写建议')]:
            value = result[key]
            lines.append(f'### {label}')
            lines.extend([f'- {v["label"]}：{v["content"]}' if isinstance(v, dict) else f'- {v}' for v in value]
                         if isinstance(value, list) else [value])
        return '\n\n'.join(line for line in lines if line)

    def for_run(self, run_id):
        with connect(self.db_path) as conn:
            return [dict(row) for row in conn.execute('SELECT j.*, b.selection_scope FROM chat_viral_jobs j JOIN chat_viral_bindings b ON b.job_id=j.id WHERE b.run_id=? ORDER BY j.rowid', (run_id,))]

    def cancel_run(self, run_id):
        with self.lock, connect(self.db_path) as conn:
            conn.execute('INSERT OR IGNORE INTO chat_viral_cancellations(run_id) VALUES (?)', (run_id,))
            # Cancellation is per subscriber; shared work may still serve other conversations.
            conn.execute('DELETE FROM chat_viral_bindings WHERE run_id=?', (run_id,))
            conn.execute("UPDATE chat_viral_jobs SET status='cancelled', content='拆解已取消' WHERE status='running' AND id NOT IN (SELECT job_id FROM chat_viral_bindings)")

    @staticmethod
    def _assert_running(job_id, conn):
        job = conn.execute('SELECT status FROM chat_viral_jobs WHERE id=?', (job_id,)).fetchone()
        if not job or job['status'] != 'running':
            raise InterruptedError('拆解已取消')
