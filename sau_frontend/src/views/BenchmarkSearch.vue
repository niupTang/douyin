<template>
  <div class="benchmark-search">
    <div class="page-header">
      <h1>抖音搜索</h1>
      <el-button @click="router.push('/benchmark-management')">查看对标库</el-button>
    </div>
    <el-tabs :model-value="searchMode" @tab-change="switchSearchMode">
      <el-tab-pane label="搜作品" name="works" />
      <el-tab-pane label="找账号" name="accounts" />
    </el-tabs>

    <section v-if="searchMode === 'works'" aria-label="搜索抖音作品">
      <el-card shadow="never" class="search-card">
        <form class="work-form" @submit.prevent="startContentSearch">
          <div class="keyword-field">
            <label for="douyin-work-keyword">作品关键词</label>
            <el-input
              id="douyin-work-keyword"
              v-model="contentKeyword"
              maxlength="160"
              placeholder="输入话题或作品里的词，例如 AI 客服部署"
            />
          </div>
          <div class="count-field">
            <label for="douyin-work-count">最多返回</label>
            <el-input-number id="douyin-work-count" v-model="contentLimit" :min="10" :max="100" :step="10" />
          </div>
          <el-button type="primary" native-type="submit" :loading="contentBusy">
            搜索作品
          </el-button>
        </form>
        <p class="search-hint">直接查找视频文案和话题。找到的作品会保存到对标作品库。</p>
      </el-card>

      <div v-if="contentBusy || contentTask || contentError" class="work-results">
        <div class="result-heading">
          <h2>{{ contentTask?.keyword || contentKeyword }}</h2>
          <span v-if="contentBusy" role="status">正在搜索抖音作品…</span>
          <span v-else-if="contentWorks.length">{{ contentWorks.length }} 条作品</span>
        </div>

        <el-alert v-if="contentError" :title="contentError" type="error" show-icon :closable="false" />
        <el-button
          v-if="needsDouyinSession"
          class="verify-button"
          :loading="contentVerifying"
          @click="openContentVerification"
        >打开抖音登录或验证</el-button>
        <el-button
          v-if="needsDouyinSession"
          class="verify-button"
          :loading="contentVerifying"
          @click="retryAfterVerification"
        >验证完成，重新搜索</el-button>
        <el-button
          v-if="!needsDouyinSession && contentLoadFailed && contentTask?.id"
          class="verify-button"
          @click="resumeContentSearch(String(contentTask.id))"
        >重试读取结果</el-button>

        <div v-if="contentWorks.length" class="work-grid">
          <article v-for="work in contentWorks" :key="work.id || work.video_url" class="work-card">
            <div class="work-cover">
              <span>{{ work.video_type === 'note' ? '图文' : '视频' }}</span>
              <img
                v-if="isHttpUrl(work.cover_url)"
                :src="work.cover_url"
                alt=""
                loading="lazy"
                referrerpolicy="no-referrer"
                @error="$event.target.hidden = true"
              />
            </div>
            <div class="work-body">
              <button v-if="isDouyinWorkUrl(work.video_url)" class="work-title" type="button" @click="openDouyinPreview(work.video_url)">
                {{ work.title || '打开抖音作品' }}
              </button>
              <strong v-else class="work-title">{{ work.title || '作品标题未获取' }}</strong>
              <p class="work-meta">
                <span>{{ work.author_name || work.account_name || '作者未获取' }}</span>
                <span>赞 {{ work.like_count || (work.like_count_value ?? '未获取') }}</span>
              </p>
              <a v-if="isDouyinWorkUrl(work.video_url)" :href="work.video_url" target="_blank" rel="noopener noreferrer">
                打开抖音原作
              </a>
            </div>
          </article>
        </div>

        <el-empty
          v-else-if="!contentBusy && !contentError && contentTask?.status === 'success'"
          description="没有找到作品。可以换一个更具体的话题或短一些的关键词。"
          :image-size="90"
        />
      </div>
    </section>

    <el-card v-else shadow="never" class="auto-card">
      <template #header>
        <div class="card-header">
          <span>自动找对标</span>
          <el-button type="primary" :loading="autoDiscovering" @click="autoDiscoverAccounts">
            搜索候选账号
          </el-button>
        </div>
      </template>
      <el-form label-width="100px">
        <el-form-item label="对标关键词">
          <el-input
            v-model="autoKeywords"
            type="textarea"
            :rows="3"
            placeholder="例如：AI 自媒体、知识付费、个人IP。多个关键词用逗号或换行分隔"
          />
        </el-form-item>
        <div class="auto-options">
          <el-form-item label="找账号数">
            <el-input-number v-model="autoLimit" :min="1" :max="20" />
          </el-form-item>
          <el-form-item label="每号作品数">
            <el-input-number v-model="autoMaxVideos" :min="1" :max="30" />
          </el-form-item>
        </div>
      </el-form>
      <el-alert
        v-if="autoResult"
        :title="autoResult.status === 'failed' || autoResult.status === 'interrupted' ? autoResult.error : `找到 ${autoResult.summary?.found || 0} 个候选，已读取 ${autoResult.summary?.ready || 0} 个，失败 ${autoResult.summary?.failed || 0} 个，已入库 ${autoResult.summary?.imported || 0} 个`"
        :type="['failed', 'interrupted'].includes(autoResult.status) ? 'error' : 'info'"
        :closable="false"
        show-icon
      />
      <p class="empty-content">先搜索账号并读取作品，展开候选查看内容；觉得合适再加入对标库。搜索本身不会添加账号。</p>
      <el-table v-if="autoResult?.candidates?.length" :data="autoResult.candidates" row-key="id" class="auto-results">
        <el-table-column type="expand">
          <template #default="scope">
            <div style="padding: 16px 24px">
              <p>{{ scope.row.bio || '暂无简介' }}</p>
              <el-table v-if="scope.row.videos?.length" :data="scope.row.videos" size="small">
                <el-table-column label="作品" min-width="380">
                  <template #default="item">
                    <el-link type="primary" @click.prevent="openDouyinPreview(item.row.video_url)">{{ item.row.title || '打开作品' }}</el-link>
                  </template>
                </el-table-column>
                <el-table-column label="页面赞数（待核对）" width="170">
                  <template #default="item">{{ item.row.like_count || '未获取' }}</template>
                </el-table-column>
              </el-table>
              <el-empty v-else :description="scope.row.error || '正在读取作品，请稍候'" :image-size="60" />
            </div>
          </template>
        </el-table-column>
        <el-table-column label="候选账号" min-width="210">
          <template #default="scope">
            <div class="auto-account-name">{{ scope.row.nickname || '待识别账号' }}</div>
            <el-link type="primary" @click.prevent="openDouyinPreview(scope.row.homepage_url)">查看主页</el-link>
          </template>
        </el-table-column>
        <el-table-column prop="source_keyword" label="来源关键词" min-width="140" />
        <el-table-column prop="followers_count" label="粉丝" width="130" />
        <el-table-column label="已读取作品" width="110">
          <template #default="scope">{{ scope.row.videos?.length || 0 }}</template>
        </el-table-column>
        <el-table-column label="状态" min-width="180">
          <template #default="scope">
            <span>{{ ({ pending: '正在读取作品', ready: '待你判断', failed: '读取失败', imported: '已入库' })[scope.row.status] }}</span>
            <p v-if="scope.row.error" class="empty-content">{{ scope.row.error }}</p>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="scope">
            <el-button type="primary" size="small" :loading="importingCandidates.has(scope.row.id)"
              :disabled="scope.row.status !== 'ready' || scope.row.already_in_library"
              @click="importCandidate(scope.row)">
              {{ scope.row.status === 'imported' || scope.row.already_in_library ? '已在对标库' : '加入对标库' }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { benchmarkApi } from '@/api/benchmark'
import { useDouyinPreview } from '@/composables/useDouyinPreview'

const router = useRouter()
const route = useRoute()
const { openDouyinPreview } = useDouyinPreview()
const searchMode = computed(() => route.query.mode === 'works'
  ? 'works' : route.query.mode === 'accounts' || route.query.discovery_task_id ? 'accounts' : 'works')
const switchSearchMode = (mode) => router.replace({ query: { ...route.query, mode } })
const contentKeyword = ref('')
const contentLimit = ref(30)
const contentBusy = ref(false)
const contentTask = ref(null)
const contentWorks = ref([])
const contentError = ref('')
const contentLoadFailed = ref(false)
const contentVerifying = ref(false)
const needsDouyinSession = computed(() => /登录|扫码|验证/.test(contentError.value))
const contentStorageKey = 'sunbird-douyin-content-search-task'
let contentTimer = null
let contentRun = 0
let contentResumed = false

const isHttpUrl = (value) => /^https?:\/\//i.test(value || '')
const isDouyinWorkUrl = (value) => /^https:\/\/(?:www\.)?douyin\.com\/(?:video|note)\/\d+(?:[/?#]|$)/i.test(value || '')
const stopContentPolling = () => {
  if (contentTimer) clearTimeout(contentTimer)
  contentTimer = null
}

async function readContentSearch(taskId, run) {
  try {
    const { data } = await benchmarkApi.getContentSearchTask(taskId)
    if (run !== contentRun) return
    contentTask.value = data
    if (!contentKeyword.value) contentKeyword.value = data.keyword || ''
    if (['pending', 'running'].includes(data.status)) {
      contentTimer = setTimeout(() => readContentSearch(taskId, run), 1800)
      return
    }
    contentBusy.value = false
    if (data.status !== 'success') {
      contentError.value = data.error_message || '这次搜索未完成，请重新搜索。'
    }
    if (data.status === 'success' || data.collected_count > 0) {
      const { data: results } = await benchmarkApi.getContentSearchResults(taskId)
      if (run !== contentRun) return
      contentWorks.value = results
    }
  } catch (error) {
    if (run !== contentRun) return
    contentBusy.value = false
    if (error.response?.status === 404) {
      localStorage.removeItem(contentStorageKey)
      contentTask.value = null
      contentError.value = '上一次搜索已不可用，请重新搜索。'
      return
    }
    contentLoadFailed.value = true
    contentError.value = error.response?.data?.msg || error.message || '读取搜索结果失败，请重试。'
  }
}

function resumeContentSearch(taskId) {
  if (!/^\d+$/.test(taskId || '')) return
  stopContentPolling()
  contentError.value = ''
  contentLoadFailed.value = false
  contentBusy.value = true
  readContentSearch(taskId, ++contentRun)
}

async function startContentSearch() {
  const keyword = contentKeyword.value.trim()
  if (!keyword) {
    ElMessage.warning('请输入想找的作品关键词')
    return
  }
  if (contentBusy.value) return
  stopContentPolling()
  const run = ++contentRun
  contentBusy.value = true
  contentTask.value = null
  contentWorks.value = []
  contentError.value = ''
  contentLoadFailed.value = false
  try {
    const { data } = await benchmarkApi.createContentSearch({ keyword, targetCount: contentLimit.value || 30 })
    if (run !== contentRun) return
    const taskId = String(data.task_id)
    contentTask.value = { id: taskId, keyword }
    localStorage.setItem(contentStorageKey, taskId)
    await router.replace({ query: { ...route.query, mode: 'works', work_task_id: taskId } })
    await readContentSearch(taskId, run)
  } catch (error) {
    if (run !== contentRun) return
    contentBusy.value = false
    contentError.value = error.response?.data?.msg || error.message || '发起作品搜索失败，请重试。'
  }
}

async function openContentVerification() {
  contentVerifying.value = true
  try {
    const keyword = contentTask.value?.keyword || contentKeyword.value.trim()
    if (keyword) {
      await benchmarkApi.openDouyinPreview(`https://www.douyin.com/search/${encodeURIComponent(keyword)}?type=video`)
    } else {
      await benchmarkApi.openDouyinLogin()
    }
    ElMessage.info('在抖音窗口完成登录或验证，再点「验证完成，重新搜索」。')
  } catch (error) {
    contentError.value = error.response?.data?.msg || error.message || '无法打开抖音登录窗口。'
  } finally {
    contentVerifying.value = false
  }
}

async function retryAfterVerification() {
  contentVerifying.value = true
  try {
    await benchmarkApi.saveDouyinSession()
    await startContentSearch()
  } catch (error) {
    contentError.value = error.response?.data?.msg || '保存抖音会话失败，请重试。'
  } finally {
    contentVerifying.value = false
  }
}

const autoKeywords = ref('')
const autoLimit = ref(5)
const autoMaxVideos = ref(10)
const autoDiscovering = ref(false)
const autoResult = ref(null)

const importingCandidates = ref(new Set())
const discoveryStorageKey = 'sunbird-benchmark-discovery-task'
let discoveryPollTimer = null
let discoveryPolling = false
let disposed = false

const stopDiscoveryPolling = () => {
  if (discoveryPollTimer) clearInterval(discoveryPollTimer)
  discoveryPollTimer = null
}

const refreshDiscovery = async (taskId) => {
  if (disposed || discoveryPolling) return
  discoveryPolling = true
  try {
    const response = await benchmarkApi.getCandidateDiscovery(taskId)
    if (disposed) return
    autoResult.value = response.data
    autoDiscovering.value = ['queued', 'running'].includes(autoResult.value.status)
    if (!autoDiscovering.value) stopDiscoveryPolling()
  } catch (error) {
    stopDiscoveryPolling()
    autoDiscovering.value = false
    if (error.response?.status === 404) localStorage.removeItem(discoveryStorageKey)
    ElMessage.error('读取候选进度失败，可刷新页面后继续查看')
  } finally {
    discoveryPolling = false
  }
}

const watchDiscovery = (taskId) => {
  stopDiscoveryPolling()
  discoveryPollTimer = setInterval(() => refreshDiscovery(taskId), 1800)
}

const autoDiscoverAccounts = async () => {
  if (!autoKeywords.value.trim()) {
    ElMessage.warning('请先填写对标关键词')
    return
  }
  stopDiscoveryPolling()
  autoDiscovering.value = true
  try {
    const response = await benchmarkApi.discoverCandidates({
      keywords: autoKeywords.value, limit: autoLimit.value, maxVideos: autoMaxVideos.value
    })
    autoResult.value = response.data
    localStorage.setItem(discoveryStorageKey, response.data.id)
    if (['queued', 'running'].includes(response.data.status)) watchDiscovery(response.data.id)
    else autoDiscovering.value = false
    ElMessage.success('已开始搜索候选，确认前不会入库')
  } catch (error) {
    autoDiscovering.value = false
    ElMessage.error(error.response?.data?.msg || '搜索候选失败')
  }
}

const importCandidate = async (candidate) => {
  if (importingCandidates.value.has(candidate.id)) return
  importingCandidates.value.add(candidate.id)
  try {
    await benchmarkApi.importCandidate(autoResult.value.id, candidate.id)
    candidate.status = 'imported'
    candidate.already_in_library = true
    await refreshDiscovery(autoResult.value.id)
    ElMessage.success('已加入对标库')
  } catch (error) {
    ElMessage.error(error.response?.data?.msg || '加入对标库失败')
  } finally {
    importingCandidates.value.delete(candidate.id)
  }
}

const resumeDiscovery = async (requestedTaskId) => {
  stopDiscoveryPolling()
  const taskId = typeof requestedTaskId === 'string' && requestedTaskId
    ? requestedTaskId : localStorage.getItem(discoveryStorageKey)
  if (taskId) {
    localStorage.setItem(discoveryStorageKey, taskId)
    await refreshDiscovery(taskId)
    if (autoDiscovering.value) watchDiscovery(taskId)
  }
}

watch(
  [searchMode, () => route.query.discovery_task_id, () => route.query.work_task_id],
  ([mode, discoveryTaskId, workTaskId]) => {
    if (mode === 'accounts') {
      resumeDiscovery(discoveryTaskId)
    } else if (!contentResumed || (workTaskId && workTaskId !== String(contentTask.value?.id))) {
      contentResumed = true
      const requested = typeof workTaskId === 'string' && /^\d+$/.test(workTaskId) ? workTaskId : null
      resumeContentSearch(requested || localStorage.getItem(contentStorageKey))
    }
  },
  { immediate: true },
)
onBeforeUnmount(() => {
  disposed = true
  stopDiscoveryPolling()
  stopContentPolling()
  contentRun++
})
</script>

<style scoped>
.page-header, .card-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.page-header { margin-bottom: 20px; }
h1 { margin: 0; font-size: 24px; font-weight: 600; }
.auto-options { display: flex; flex-wrap: wrap; gap: 16px; }
.auto-results { margin-top: 12px; }
.auto-account-name { margin-bottom: 4px; font-weight: 600; }
.empty-content { color: #909399; font-size: 13px; }
.work-form { display: flex; align-items: end; gap: 16px; flex-wrap: wrap; }
.work-form label { display: block; color: var(--el-text-color-primary); font-size: 14px; font-weight: 600; margin-bottom: 8px; }
.keyword-field { flex: 1 1 280px; min-width: 0; }
.count-field { flex: 0 0 auto; }
.search-hint { margin: 14px 0 0; color: var(--el-text-color-secondary); font-size: 13px; }
.work-results { margin-top: 24px; }
.result-heading { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 12px; margin-bottom: 12px; }
.result-heading h2 { margin: 0; font-size: 17px; overflow-wrap: anywhere; }
.result-heading span, .work-meta { color: var(--el-text-color-secondary); font-size: 13px; }
.verify-button, .work-grid { margin-top: 12px; }
.work-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 295px), 1fr)); gap: 12px; }
.work-card { display: grid; grid-template-columns: 76px minmax(0, 1fr); gap: 12px; padding: 12px; border: 1px solid var(--el-border-color-lighter); border-radius: 10px; background: var(--el-bg-color); }
.work-cover { position: relative; align-self: start; aspect-ratio: 3 / 4; border-radius: 6px; overflow: hidden; background: var(--el-fill-color-light); }
.work-cover img { width: 100%; height: 100%; object-fit: cover; }
.work-cover span { position: absolute; left: 5px; bottom: 5px; padding: 2px 5px; border-radius: 3px; background: #000b; color: #fff; font-size: 11px; }
.work-body { min-width: 0; }
.work-title { color: var(--el-text-color-primary); font: inherit; font-weight: 600; text-align: left; line-height: 1.45; overflow-wrap: anywhere; }
button.work-title { padding: 0; border: 0; background: none; cursor: pointer; }
button.work-title:hover, .work-body a:hover { color: var(--el-color-primary); }
.work-meta { display: flex; flex-wrap: wrap; gap: 6px 10px; margin: 9px 0; }
.work-body a { color: var(--el-color-primary); font-size: 13px; text-underline-offset: 3px; }
</style>
