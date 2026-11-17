import { useQuery } from '@tanstack/react-query'

import { api, unwrap } from '../../api/client'

/** How many requests wait for the signed-in user (for the menu badge). */
export function useRequestCounts() {
  return useQuery({
    queryKey: ['request-counts'],
    refetchInterval: 60_000,
    queryFn: async () => unwrap(await api.GET('/api/requests/counts')),
  })
}
