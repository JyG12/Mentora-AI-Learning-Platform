// The dashboard's data, read from Supabase by the Flask backend.
//
// GET /api/dashboard is protected by the backend's require_auth: it takes the
// user id from the verified Bearer token only, so the request sends no user id
// and cannot ask for anyone else's rows. apiCall attaches the token, refreshes
// it once on a 401, and waits out a Render cold start.
import { apiCall, type ApiResult, type Profile } from './auth'

export type DashboardModule = {
  module_id: string
  workspace_id: string
  module_code: string
  created_at: string
}

export type DashboardWorkspace = {
  workspace_id: string
  name: string
  semester: string
  start_date: string | null
  created_at: string
  modules: DashboardModule[]
}

export type Dashboard = {
  profile: Profile | null
  workspaces: DashboardWorkspace[]
}

export async function fetchDashboard(): Promise<ApiResult<Dashboard>> {
  const result = await apiCall<Dashboard>('/api/dashboard')
  // Never trust the shape of a response: a proxy error page or an older
  // backend would otherwise crash the dashboard when it is mapped.
  if (result.ok && !Array.isArray(result.data.workspaces)) {
    return { ...result, ok: false, error: 'Unexpected response from the server.' }
  }
  return result
}
