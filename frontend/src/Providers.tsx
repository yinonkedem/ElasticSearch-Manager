import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { type ReactNode, useState } from 'react'

import { AuthProvider } from './auth/AuthContext'
import { PreferencesProvider } from './i18n/Preferences'

export function makeQueryClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } })
}

export function Providers({ children, queryClient }: { children: ReactNode; queryClient?: QueryClient }) {
  const [client] = useState(() => queryClient ?? makeQueryClient())
  return (
    <QueryClientProvider client={client}>
      <AuthProvider>
        {/* Language, direction and light or dark theme, around everything shown. */}
        <PreferencesProvider>{children}</PreferencesProvider>
      </AuthProvider>
    </QueryClientProvider>
  )
}
