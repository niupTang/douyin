<template>
  <div class="video-workbench">
    <header class="page-heading">
      <div>
        <h1>剪辑成片</h1>
        <p>查看 Codex 同步的成片版本、封面、字幕和剪辑问题。</p>
      </div>
      <el-button :icon="Refresh" :loading="loading" @click="loadProjects">刷新</el-button>
    </header>

    <section v-if="loadError" class="notice" role="alert">
      <strong>没能读取剪辑成片</strong>
      <p>{{ loadError }}</p>
      <el-button size="small" :disabled="loading" @click="loadProjects">重试</el-button>
    </section>
    <section v-else-if="!project" class="notice" role="status">
      <strong>{{ loading ? '正在读取剪辑成片…' : '暂无同步的成片' }}</strong>
      <p v-if="!loading">在 Codex 完成剪辑并同步后，成片会显示在这里。</p>
    </section>

    <div v-if="project" class="workbench-grid">
      <aside class="project-panel surface" aria-label="视频项目">
        <div class="panel-heading"><h2>视频项目</h2><span>{{ projects.length }} 条</span></div>
        <button
          v-for="item in projects"
          :key="item.id"
          class="project-choice"
          type="button"
          :aria-pressed="item.id === project.id"
          @click="selectProject(item)"
        >
          <img v-if="item.versions[0]?.coverUrl" :src="videoAssetUrl(item.versions[0].coverUrl)" alt="" />
          <span v-else class="project-placeholder"><el-icon><Film /></el-icon></span>
          <span>
            <strong>{{ item.title }}</strong>
            <small>{{ item.versions.length }} 个版本</small>
          </span>
        </button>
      </aside>

      <section class="detail" :aria-label="project.title">
        <div class="detail-heading">
          <div>
            <h2>{{ project.title }}</h2>
            <p v-if="version">{{ engineLabel(version.engine) }} · {{ formatDate(version.createdAt) }}</p>
          </div>
          <label v-if="version" class="version-field">
            <span>成片版本</span>
            <select :value="version.id" @change="selectVersion($event.target.value)">
              <option v-for="item in project.versions" :key="item.id" :value="item.id">
                {{ item.label }}
              </option>
            </select>
          </label>
        </div>

        <div v-if="version" class="detail-grid">
          <section class="player-panel surface" aria-labelledby="player-title">
            <div class="panel-heading">
              <h3 id="player-title">成片预览</h3>
              <span v-if="version.durationMs !== undefined">{{ formatTime(version.durationMs) }}</span>
            </div>
            <div v-if="version.videoUrl" class="player-stage">
              <video
                :key="version.previewUrl || version.videoUrl"
                ref="player"
                :poster="videoAssetUrl(version.coverUrl)"
                crossorigin="anonymous"
                controls
                playsinline
                preload="metadata"
                aria-label="成片播放器"
                @error="playerError = true"
                @loadedmetadata="onPlayerReady"
              >
                <source v-if="version.previewUrl" :src="videoAssetUrl(version.previewUrl)" type='video/webm; codecs="vp9, opus"' />
                <source :src="videoAssetUrl(version.videoUrl)" type="video/mp4" @error="playerError = true" />
                <track
                  v-if="version.subtitleTrackUrl"
                  :src="videoAssetUrl(version.subtitleTrackUrl)"
                  kind="subtitles"
                  label="中文字幕"
                  srclang="zh"
                />
              </video>
            </div>
            <p v-else class="empty-copy">该版本还没有成片文件。</p>
            <div v-if="playerError" class="player-message" role="alert">
              无法加载成片。可刷新列表后重试。
            </div>
            <p v-if="queuedSeek !== null && !playerError" class="player-message" role="status">
              正在加载视频，将跳到 {{ formatTime(queuedSeek) }}。
            </p>
            <details
              v-if="version.subtitleUrl"
              :open="subtitlesOpen"
              class="subtitle-section"
              @toggle="subtitlesOpen = $event.target.open"
            >
              <summary>字幕文字</summary>
              <p v-if="subtitleState === 'loading'" class="empty-copy" role="status">正在读取字幕…</p>
              <p v-else-if="subtitleState === 'error'" class="empty-copy" role="alert">读取字幕失败。请刷新后重试，或下载 SRT。</p>
              <p v-else-if="!cues.length" class="empty-copy">字幕文件中没有可展示的字幕段。</p>
              <ul v-else class="cue-list">
                <li v-for="cue in cues" :key="cue.id">
                  <button type="button" @click="seekTo(cue.startMs)">
                    <time>{{ formatTime(cue.startMs) }}</time>
                    <span>{{ cue.text }}</span>
                  </button>
                </li>
              </ul>
            </details>
          </section>

          <div class="detail-sidebar">
            <section class="surface" aria-labelledby="issues-title">
              <div class="panel-heading"><h3 id="issues-title">剪辑问题</h3><span>{{ version.issues?.length || 0 }} 个</span></div>
              <p v-if="!version.issues?.length" class="empty-copy">该版本没有剪辑问题记录。</p>
              <ul v-else class="issue-list">
                <li v-for="issue in version.issues" :key="issue.id" class="issue">
                  <div class="issue-topline">
                    <button v-if="hasTime(issue)" type="button" class="timestamp" @click="seekTo(issue.startMs)">
                      <el-icon><Position /></el-icon>
                      <span>{{ issueTime(issue) }}</span>
                    </button>
                    <span v-else class="time-missing">未标记时间</span>
                    <span class="issue-status" :data-tone="issueTone(issue.status)">{{ issueStatus(issue.status) }}</span>
                  </div>
                  <h4>{{ issue.title }}</h4>
                  <p v-if="issue.description">{{ issue.description }}</p>
                  <p v-if="severityLabel(issue.severity)" class="severity">严重度 {{ severityLabel(issue.severity) }}</p>
                  <div v-if="issue.fixVersionLabel" class="fix-version">
                    <el-icon><CircleCheck /></el-icon><span>修复版本 · {{ issue.fixVersionLabel }}</span>
                  </div>
                </li>
              </ul>
            </section>

            <section class="surface" aria-labelledby="assets-title">
              <div class="panel-heading"><h3 id="assets-title">封面与字幕</h3></div>
              <div class="asset-row">
                <a
                  v-if="version.coverUrl"
                  class="cover-link"
                  :href="videoAssetUrl(version.coverUrl)"
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="打开原始封面"
                >
                  <img :src="videoAssetUrl(version.coverUrl)" :alt="project.title + '封面'" />
                </a>
                <div class="asset-links">
                  <p v-if="version.coverUrl">点击封面查看原图</p>
                  <p v-else>该版本没有封面。</p>
                  <a v-if="version.subtitleUrl" class="asset-action" :href="videoAssetUrl(version.subtitleUrl)" download>
                    <el-icon><Download /></el-icon>下载字幕 SRT
                  </a>
                  <p v-else>该版本没有字幕文件。</p>
                  <a v-if="version.videoUrl" class="asset-action" :href="videoAssetUrl(version.videoUrl)" target="_blank" rel="noopener noreferrer">打开原始 MP4</a>
                </div>
              </div>
            </section>
          </div>
        </div>

        <section v-else class="notice">该项目还没有同步的成片版本。</section>
      </section>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { CircleCheck, Download, Film, Position, Refresh } from '@element-plus/icons-vue'
import { listVideoProjects, videoAssetUrl } from '@/api/videoProjects'

const route = useRoute()
const router = useRouter()
const projects = ref([])
const loading = ref(false)
const loadError = ref('')
const player = ref(null)
const playerError = ref(false)
const queuedSeek = ref(null)
const subtitlesOpen = ref(false)
const subtitleState = ref('idle')
const cues = ref([])

const project = computed(() => projects.value.find((item) => item.id === route.query.project) || projects.value[0])
const version = computed(() => {
  const versions = project.value?.versions
  return versions?.find((item) => item.id === route.query.version) || versions?.[0]
})

async function loadProjects() {
  if (loading.value) return
  loading.value = true
  loadError.value = ''
  try {
    const { data } = await listVideoProjects()
    projects.value = data.items
  } catch (error) {
    loadError.value = error.message || '请检查工作台服务后重试。'
  } finally {
    loading.value = false
  }
}

function selectProject(item) {
  router.replace({ query: { project: item.id } })
}

function selectVersion(id) {
  router.replace({ query: { project: project.value.id, version: id } })
}

const timeFormatter = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })

function formatDate(value) {
  const date = new Date(value)
  return value && Number.isFinite(date.getTime()) ? timeFormatter.format(date) : '时间未记录'
}

function formatTime(milliseconds) {
  if (!Number.isFinite(milliseconds)) return '—'
  const total = Math.max(0, Math.floor(milliseconds / 1000))
  const hours = Math.floor(total / 3600)
  const parts = [Math.floor(total / 60) % 60, total % 60]
  if (hours) parts.unshift(hours)
  return parts.map((part) => String(part).padStart(2, '0')).join(':')
}

function hasTime(issue) {
  return Number.isFinite(issue.startMs) && issue.startMs >= 0
}

function issueTime(issue) {
  const start = formatTime(issue.startMs)
  const end = formatTime(issue.endMs)
  return Number.isFinite(issue.endMs) && end !== start ? start + '–' + end : start
}

function engineLabel(value) {
  const labels = { openfilm: 'OpenFilm', ffmpeg: 'FFmpeg', manual: '手动导入', codex: 'Codex' }
  return labels[value?.toLowerCase()] || value || '来源未记录'
}

function issueStatus(value) {
  const labels = {
    open: '待处理',
    pending: '待确认',
    confirmed: '待修复',
    resolved: '已修复',
    fixed: '已修复',
    verified: '已复验',
    dismissed: '已关闭'
  }
  return labels[value] || value || '待确认'
}

function issueTone(value) {
  if (['resolved', 'fixed', 'verified'].includes(value)) return 'done'
  if (value === 'dismissed') return 'closed'
  return 'open'
}

function severityLabel(value) {
  const labels = {
    blocking: '阻断', suggestion: '建议修改', note: '备注'
  }
  return labels[value] || ''
}

function seekTo(milliseconds) {
  if (!player.value || !Number.isFinite(milliseconds)) return
  queuedSeek.value = milliseconds
  if (player.value.readyState >= 1) onPlayerReady()
  else player.value.load()
  player.value.scrollIntoView({ block: 'nearest' })
}

function onPlayerReady() {
  playerError.value = false
  if (!player.value || queuedSeek.value === null) return
  player.value.currentTime = Math.min(queuedSeek.value / 1000, player.value.duration)
  queuedSeek.value = null
}

function parseSubtitles(text) {
  return text.trim().split(/\r?\n\s*\r?\n/).flatMap((block, id) => {
    const lines = block.split(/\r?\n/)
    const timingIndex = lines.findIndex((line) => line.includes('-->'))
    if (timingIndex < 0) return []
    const timing = lines[timingIndex].match(/^\s*(\d+):(\d{2}):(\d{2})[,.](\d{3})\s+-->/)
    const cueText = lines.slice(timingIndex + 1).join('\n').trim()
    if (!timing || !cueText) return []
    const [, h, m, s, ms] = timing.map(Number)
    return [{ id, startMs: ((h * 60 + m) * 60 + s) * 1000 + ms, text: cueText }]
  })
}

watch(() => version.value?.id, () => {
  playerError.value = false
  queuedSeek.value = null
})

watch([subtitlesOpen, () => version.value?.subtitleUrl], async ([open, url], _previous, onCleanup) => {
  cues.value = []
  subtitleState.value = 'idle'
  if (!open || !url) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  subtitleState.value = 'loading'
  try {
    const response = await fetch(videoAssetUrl(url), { signal: controller.signal })
    if (!response.ok) throw new Error('字幕读取失败')
    const text = await response.text()
    if (controller.signal.aborted) return
    cues.value = parseSubtitles(text)
    subtitleState.value = 'loaded'
  } catch (error) {
    if (error.name !== 'AbortError') subtitleState.value = 'error'
  }
})

onMounted(loadProjects)
</script>

<style scoped>
.video-workbench {
  --ink: #1a2433;
  --muted: #627082;
  --line: #e2e8ee;
  color: var(--ink);
}

.page-heading,
.detail-heading,
.panel-heading,
.issue-topline {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.page-heading { margin-bottom: 24px; }
.page-heading h1 { margin: 0 0 6px; font-size: clamp(24px, 3vw, 32px); letter-spacing: -.03em; }
.page-heading p,
.detail-heading p { margin: 0; color: var(--muted); line-height: 1.5; }
.notice {
  padding: 28px;
  margin-bottom: 14px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: #fff;
}
.notice p { margin: 8px 0 0; color: var(--muted); }
.notice button { margin-top: 12px; }

.workbench-grid {
  display: grid;
  grid-template-columns: minmax(174px, 225px) minmax(0, 1fr);
  gap: 18px;
  align-items: start;
}
.surface {
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: #fff;
}
.panel-heading { padding: 15px 16px; border-bottom: 1px solid var(--line); }
.panel-heading h2,
.panel-heading h3 { margin: 0; font-size: 15px; }
.panel-heading > span { font-size: 12px; color: var(--muted); font-variant-numeric: tabular-nums; }

.project-panel { padding-bottom: 8px; }
.project-choice {
  display: flex;
  gap: 11px;
  align-items: center;
  width: calc(100% - 16px);
  margin: 8px 8px 0;
  padding: 8px;
  border: 1px solid transparent;
  border-radius: 9px;
  background: transparent;
  text-align: left;
  color: var(--ink);
  cursor: pointer;
}
.project-choice[aria-pressed='true'] {
  border-color: #facdc7;
  background: #fff4f1;
}
.project-choice img,
.project-placeholder {
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  width: 40px;
  height: 52px;
  object-fit: cover;
  border-radius: 5px;
  background: #e8edf4;
  color: var(--muted);
}
.project-choice strong,
.project-choice small {
  display: block;
  overflow-wrap: anywhere;
  line-height: 1.45;
}
.project-choice strong { font-size: 13px; }
.project-choice small { margin-top: 3px; color: var(--muted); }

.detail { min-width: 0; container-type: inline-size; }
.detail-heading { align-items: end; margin: 0 0 14px; }
.detail-heading h2 {
  margin: 0 0 5px;
  font-size: clamp(18px, 2vw, 24px);
  line-height: 1.35;
  overflow-wrap: anywhere;
}
.detail-heading p { font-size: 12px; }
.version-field { flex: 0 1 184px; display: grid; gap: 5px; min-width: 110px; }
.version-field > span { font-size: 12px; color: var(--muted); }
.version-field select {
  width: 100%;
  padding: 7px 9px;
  border: 1px solid #ccd7e2;
  border-radius: 7px;
  color: var(--ink);
  background: #fff;
  font: inherit;
  font-size: 13px;
}
.detail-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.24fr) minmax(228px, 1fr);
  gap: 14px;
  align-items: start;
}
.detail-sidebar { display: grid; gap: 14px; min-width: 0; }
.player-stage {
  display: grid;
  place-items: center;
  min-height: 240px;
  background: #101820;
}
.player-stage video {
  display: block;
  width: 100%;
  max-height: min(59vh, 570px);
  min-height: 180px;
  object-fit: contain;
}
.player-message,
.empty-copy { margin: 0; padding: 15px 16px; color: var(--muted); font-size: 13px; line-height: 1.5; }

.issue-list,
.cue-list { margin: 0; padding: 0; list-style: none; }
.issue { padding: 15px 16px; }
.issue + .issue { border-top: 1px solid var(--line); }
.issue-topline { align-items: flex-start; flex-wrap: wrap; }
.issue h4 { margin: 10px 0 6px; font-size: 15px; }
.issue p { margin: 0 0 8px; color: var(--muted); font-size: 13px; line-height: 1.65; white-space: pre-line; overflow-wrap: anywhere; }
.timestamp,
.issue-status,
.time-missing {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 7px;
  border-radius: 6px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.timestamp {
  border: 0;
  background: #edf4fa;
  color: #295271;
  cursor: pointer;
}
.timestamp:hover { background: #dcecf8; }
.time-missing { color: var(--muted); }
.issue-status { background: #fff0dd; color: #83511b; }
.issue-status[data-tone='done'] { background: #e3f3ec; color: #27674e; }
.issue-status[data-tone='closed'] { background: #edf0f3; color: #546070; }
.issue p.severity { font-size: 12px; }
.fix-version {
  display: flex;
  gap: 6px;
  align-items: center;
  color: #27674e;
  font-size: 12px;
}

.asset-row { display: flex; align-items: center; gap: 12px; padding: 14px 16px; }
.cover-link { display: block; flex: 0 0 74px; line-height: 0; }
.cover-link img { width: 100%; height: auto; max-height: 128px; object-fit: contain; border-radius: 6px; }
.asset-links { min-width: 0; display: flex; flex-direction: column; align-items: flex-start; gap: 6px; }
.asset-links p { margin: 0; color: var(--muted); font-size: 12px; line-height: 1.5; }
.asset-action { display: inline-flex; align-items: center; gap: 5px; color: #295271; font-size: 13px; }
.subtitle-section { border-top: 1px solid var(--line); }
.subtitle-section summary { padding: 14px 16px; color: #295271; font-size: 13px; cursor: pointer; }
.cue-list { max-height: 240px; overflow: auto; }
.cue-list button {
  display: flex;
  width: 100%;
  gap: 9px;
  padding: 7px 16px;
  border: 0;
  background: #fff;
  color: var(--ink);
  text-align: left;
  cursor: pointer;
}
.cue-list button:hover { background: #f4f8fb; }
.cue-list time { color: #295271; font-variant-numeric: tabular-nums; }
.cue-list span { white-space: pre-line; overflow-wrap: anywhere; }
:where(button, a, summary, select):focus-visible { outline: 2px solid #295271; outline-offset: 2px; }

@media (max-width: 1210px) {
  .workbench-grid { grid-template-columns: 170px minmax(0, 1fr); gap: 12px; }
}
@container (max-width: 515px) {
  .detail-grid { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 640px) {
  .workbench-grid { grid-template-columns: minmax(0, 1fr); }
  .detail-heading { align-items: start; flex-direction: column; }
  .version-field { flex-basis: auto; width: 100%; }
}
</style>
