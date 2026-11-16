import { useAuth } from '../auth/AuthContext'
import { FleetPage } from './FleetPage'
import { MyProjects } from './projects/MyProjects'

/** Admins and viewers start on the fleet; developers on their own projects. */
export function HomePage() {
  const { hasRole } = useAuth()
  return hasRole('viewer') ? <FleetPage /> : <MyProjects />
}
