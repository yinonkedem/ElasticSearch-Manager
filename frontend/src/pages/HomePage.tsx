import { useAuth } from '../auth/AuthContext'
import { FleetPage } from './FleetPage'
import { PlaceholderPage } from './PlaceholderPage'

/** Admins and viewers start on the fleet; developers get their own projects view in milestone M4. */
export function HomePage() {
  const { hasRole } = useAuth()
  if (hasRole('viewer')) return <FleetPage />
  return (
    <PlaceholderPage
      title="My projects"
      milestone="M4"
      description="Your team's indices, usage and requests will appear here. Until then, ask your DBA team for access details."
    />
  )
}
