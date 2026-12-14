import axios from 'axios'
import { ElMessage } from 'element-plus'
import router from '@/router'
import { useUserStore } from '@/stores/user'

const request = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || 'http://localhost:5409',
  headers: {
    'Content-Type': 'application/json'
  }
})

const AUTH_REQUIRED = 'WORKBENCH_AUTH_REQUIRED'
const invalidLicenseCodes = new Set([
  'LICENSE_REQUIRED',
  'LICENSE_EXPIRED',
  'OFFLINE_GRACE_EXPIRED',
  'LICENSE_DEVICE_MISMATCH',
  'LICENSE_SIGNATURE_INVALID'
])

let pendingRenewal = null
let lastRenewal = null

function workbenchToken() {
  return localStorage.getItem('auth_mode') === 'license' ? localStorage.getItem('token') : null
}

function reasonCode(data) {
  return data?.data?.reasonCode || data?.reasonCode
}

async function loadRenewedSession() {
  if (window.sunbirdDesktop?.licenseStatus) {
    return window.sunbirdDesktop.licenseStatus()
  }
  try {
    const response = await axios.post('/runtime/license/web-session', {}, {
      baseURL: request.defaults.baseURL,
      timeout: 8000
    })
    return response.data?.data
  } catch (error) {
    const data = error.response?.data
    const code = reasonCode(data)
    if (invalidLicenseCodes.has(code)) {
      return { license: { reasonCode: code, message: data.message || data.msg } }
    }
    throw error
  }
}

async function renewWorkbenchSession(rejectedToken) {
  try {
    const session = await loadRenewedSession()
    if (workbenchToken() !== rejectedToken) return null
    if (session?.license?.valid && session.token && session.user) {
      useUserStore().setSession(session)
      lastRenewal = { from: rejectedToken, to: session.token }
      return session.token
    }
    if (invalidLicenseCodes.has(session?.license?.reasonCode)) {
      lastRenewal = null
      useUserStore().logout()
      const current = router.currentRoute.value
      ElMessage.error(session.license.message || '请重新登录')
      if (current.path !== '/login') {
        await router.replace({ path: '/login', query: { redirect: current.fullPath } })
      }
      return null
    }
    ElMessage.error('暂时无法恢复工作台会话，请稍后重试')
  } catch {
    if (workbenchToken() === rejectedToken) {
      ElMessage.error('暂时无法恢复工作台会话，请稍后重试')
    }
  }
  return null
}

function recoverWorkbenchSession(rejectedToken) {
  const currentToken = workbenchToken()
  if (currentToken !== rejectedToken) {
    // Late 401s can reuse a successful renewal of the same session, but never a different login.
    return lastRenewal?.from === rejectedToken && lastRenewal?.to === currentToken ? currentToken : null
  }
  if (pendingRenewal?.rejectedToken === rejectedToken) return pendingRenewal.promise
  const renewal = { rejectedToken }
  renewal.promise = renewWorkbenchSession(rejectedToken).finally(() => {
    if (pendingRenewal === renewal) pendingRenewal = null
  })
  pendingRenewal = renewal
  return renewal.promise
}

request.interceptors.request.use(
  (config) => {
    const url = config.url || ''
    const isLocalApi = config.baseURL === request.defaults.baseURL &&
      /^\/(?!\/)/.test(url) && !url.includes('\\')
    const isKoubo = url === '/api/koubo' || url.startsWith('/api/koubo/')
    const isLicense = url.startsWith('/runtime/license/')
    const token = !isLocalApi || isLicense
      ? null : isKoubo ? localStorage.getItem('koubo_admin_token') : workbenchToken()
    if (config._expectedWorkbenchToken && config._expectedWorkbenchToken !== token) {
      throw new axios.CanceledError('工作台会话已变化')
    }
    if (token) config.headers.Authorization = `Bearer ${token}`
    config._sentWorkbenchToken = !isKoubo ? token : null
    return config
  },
  (error) => Promise.reject(error)
)

request.interceptors.response.use(
  (response) => {
    const { data } = response
    const businessCode = Number(data?.code)
    if (data?.success || (businessCode >= 200 && businessCode < 300)) {
      return data
    }
    ElMessage.error(data.message || data.msg || '请求失败')
    return Promise.reject(new Error(data.message || data.msg || '请求失败'))
  },
  async (error) => {
    if (axios.isCancel(error)) return Promise.reject(error)
    const { config, response } = error
    if (response?.status === 401 && reasonCode(response.data) === AUTH_REQUIRED &&
        config?._sentWorkbenchToken && !config._expectedWorkbenchToken) {
      const token = await recoverWorkbenchSession(config._sentWorkbenchToken)
      if (token && workbenchToken() === token) {
        // This marker comes from the auth gate before the request handler runs.
        return request({ ...config, _expectedWorkbenchToken: token })
      }
    } else if (response) {
      ElMessage.error(response.data?.message || response.data?.msg || '请求失败')
    } else {
      ElMessage.error('网络连接失败')
    }
    return Promise.reject(error)
  }
)

export const http = {
  get(url, params) {
    return request.get(url, { params })
  },

  post(url, data, config = {}) {
    return request.post(url, data, config)
  },

  put(url, data, config = {}) {
    return request.put(url, data, config)
  },

  delete(url, params) {
    return request.delete(url, { params })
  },

  upload(url, formData) {
    return request.post(url, formData, {
      headers: {
        'Content-Type': 'multipart/form-data'
      }
    })
  }
}

export default request
