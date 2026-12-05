import StudyApp from './StudyApp'
import LoginPage from './views/LoginPage'

/**
 * LoginPage owns the session, so it decides when the study platform is allowed
 * to render.
 */
export default function App() {
  return <LoginPage authedView={StudyApp} />
}
