import { http } from '@/utils/request'

export const scriptGenerationApi = {
  recommend(source, requirements) {
    return http.post('/script-generation/recommendations', { source, requirements })
  },
  createIdentityScript(identityProfile, radarResult, benchmarkAnalysis = {}) {
    return http.post('/script-generation/identity', {
      identityProfile,
      radarResult,
      benchmarkAnalysis
    })
  }
}
