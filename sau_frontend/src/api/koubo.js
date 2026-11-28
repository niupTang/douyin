import { http } from '@/utils/request'

export const kouboApi = {
  markPublished(projectId, payload) {
    return http.post(`/api/koubo/projects/${projectId}/publish-result`, payload)
  }
}
