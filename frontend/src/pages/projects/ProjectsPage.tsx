import { PlusOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Flex, Table, Tabs, Tag, Tooltip, Typography } from 'antd'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { api, type Project, type UnownedFamily, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { KindTag, ModeTag } from '../../components/CatalogTags'
import { ClassificationTag, CriticalityTag } from '../../components/ProjectTags'
import { bytes, count, rate } from '../../utils/format'
import { ProjectForm } from './ProjectForm'
import { t } from '../../i18n'

export function useProjects() {
  return useQuery({
    queryKey: ['projects'],
    queryFn: async (): Promise<Project[]> => unwrap(await api.GET('/api/projects')),
  })
}

function lead(project: Project): string {
  const contacts = project.contacts as { role?: string; name?: string }[]
  return (contacts.find((c) => c.role === 'lead') ?? contacts[0])?.name ?? '–'
}

function ProjectList({ onNew }: { onNew: () => void }) {
  const projects = useProjects()
  const { hasRole } = useAuth()
  return (
    <Flex vertical gap={12}>
      {hasRole('admin') && (
        <Button type="primary" icon={<PlusOutlined />} onClick={onNew} style={{ alignSelf: 'flex-start' }}>{t('New project')}</Button>
      )}
      {projects.isError && <Alert type="error" showIcon title={projects.error.message} />}
      <Table<Project>
        rowKey="id"
        loading={projects.isPending}
        dataSource={projects.data}
        pagination={{ pageSize: 50, hideOnSinglePage: true }}
        scroll={{ x: 1000 }}
        locale={{ emptyText: t('No projects yet. Create one for each team that uses Elasticsearch.') }}
        columns={[
          {
            title: t('Project'),
            key: 'name',
            render: (_, p) => (
              <Flex vertical gap={2}>
                <Flex gap={6} align="center" wrap>
                  <Link to={`/projects/${p.id}`}>
                    <Typography.Text strong>{p.name}</Typography.Text>
                  </Link>
                  {p.retired_at && <Tag>{t('retired')}</Tag>}
                </Flex>
                <Flex gap={2} wrap>
                  <Typography.Text code>{p.slug}</Typography.Text>
                  <CriticalityTag value={p.criticality} />
                  <ClassificationTag value={p.classification} />
                </Flex>
              </Flex>
            ),
          },
          { title: t('Team'), dataIndex: 'team', render: (team: string | null) => team ?? '–' },
          { title: t('Lead'), key: 'lead', render: (_, p) => lead(p) },
          { title: t('Index patterns'), dataIndex: 'patterns', align: 'right', sorter: (a, b) => a.patterns - b.patterns },
          { title: t('Documents'), dataIndex: 'docs', align: 'right', render: (v: number) => count(v) },
          {
            title: t('Size'),
            dataIndex: 'store_bytes',
            align: 'right',
            render: (v: number) => bytes(v),
            sorter: (a, b) => a.store_bytes - b.store_bytes,
            defaultSortOrder: 'descend',
          },
          { title: t('Indexing'), dataIndex: 'indexing_rate', align: 'right', render: (v: number) => rate(v) },
          { title: t('Members'), dataIndex: 'members', align: 'right' },
        ]}
      />
    </Flex>
  )
}

function UnownedList({ onCreate }: { onCreate: (slug: string) => void }) {
  const { message } = App.useApp()
  const { hasRole } = useAuth()
  const queryClient = useQueryClient()
  const unowned = useQuery({
    queryKey: ['unowned'],
    queryFn: async (): Promise<UnownedFamily[]> => unwrap(await api.GET('/api/ownership/unowned')),
  })
  const assign = useMutation({
    mutationFn: async ({ familyId, projectId }: { familyId: number; projectId: number }) =>
      unwrap(await api.PUT('/api/catalog/families/{family_id}/owner', { params: { path: { family_id: familyId } }, body: { project_id: projectId } })),
    onSuccess: (owner) => {
      void message.success(t('Assigned to {project}', { project: owner.project }))
      void queryClient.invalidateQueries({ queryKey: ['unowned'] })
      void queryClient.invalidateQueries({ queryKey: ['projects'] })
    },
    onError: (error) => void message.error(error.message),
  })
  const admin = hasRole('admin')

  return (
    <Flex vertical gap={12}>
      <Typography.Text type="secondary">{t("Index patterns no project owns. A project owns a pattern when its _meta names the project (ES Manager's own provisioning sets it), when one of the project's rules matches it, or when an admin assigns it.")}</Typography.Text>
      {unowned.isError && <Alert type="error" showIcon title={unowned.error.message} />}
      <Table<UnownedFamily>
        rowKey="id"
        loading={unowned.isPending}
        dataSource={unowned.data}
        pagination={{ pageSize: 50, hideOnSinglePage: true }}
        scroll={{ x: 1000 }}
        locale={{ emptyText: t('Every index pattern has an owner.') }}
        columns={[
          {
            title: t('Index pattern'),
            key: 'name',
            render: (_, f) => (
              <Flex vertical gap={2}>
                <Link to={`/catalog/families/${f.id}`}>{f.name}</Link>
                <Flex gap={2}>
                  <KindTag kind={f.kind} />
                  <ModeTag mode={f.index_mode} />
                </Flex>
              </Flex>
            ),
          },
          { title: t('Cluster'), key: 'cluster', render: (_, f) => <Flex gap={6}><Tag>{f.environment}</Tag>{f.cluster}</Flex> },
          { title: t('Size'), dataIndex: 'store_bytes', align: 'right', render: (v: number) => bytes(v) },
          {
            title: t('Probably owned by'),
            key: 'suggestions',
            render: (_, f) =>
              f.suggestions.length === 0 ? (
                <Typography.Text type="secondary">{t('no clue: assign it, or add a rule to a project')}</Typography.Text>
              ) : (
                <Flex vertical gap={6}>
                  {f.suggestions.map((s) => (
                    <Flex key={s.project} gap={8} align="center" wrap>
                      <Tooltip title={s.reasons.join(' · ')}>
                        <Tag color={s.project_id ? 'blue' : undefined}>{s.project}</Tag>
                      </Tooltip>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        {s.reasons[0]}
                        {s.reasons.length > 1 && ` (+${s.reasons.length - 1})`}
                      </Typography.Text>
                      {admin &&
                        (s.project_id ? (
                          <Button size="small" loading={assign.isPending}
                            onClick={() => assign.mutate({ familyId: f.id, projectId: s.project_id as number })}>{t('Assign')}</Button>
                        ) : (
                          <Button size="small" onClick={() => onCreate(s.project)}>{t('Create project')}</Button>
                        ))}
                    </Flex>
                  ))}
                </Flex>
              ),
          },
        ]}
      />
    </Flex>
  )
}

export function ProjectsPage() {
  const [params, setParams] = useSearchParams()
  const [form, setForm] = useState<{ open: boolean; slug?: string }>({ open: false })
  const unowned = useQuery({
    queryKey: ['unowned'],
    queryFn: async (): Promise<UnownedFamily[]> => unwrap(await api.GET('/api/ownership/unowned')),
  })
  return (
    <>
      <Typography.Title level={2}>{t('Projects')}</Typography.Title>
      <Typography.Paragraph type="secondary">{t('The teams using these clusters: who they are, how to reach them, and which index patterns they own.')}</Typography.Paragraph>
      <Tabs
        activeKey={params.get('tab') ?? 'projects'}
        onChange={(key) => setParams({ tab: key }, { replace: true })}
        items={[
          { key: 'projects', label: t('Projects'), children: <ProjectList onNew={() => setForm({ open: true })} /> },
          {
            key: 'unowned',
            label: unowned.data ? t('Unowned index patterns ({count})', { count: unowned.data.length }) : t('Unowned index patterns'),
            children: <UnownedList onCreate={(slug) => setForm({ open: true, slug })} />,
          },
        ]}
      />
      <ProjectForm open={form.open} suggestedSlug={form.slug} onClose={() => setForm({ open: false })} />
    </>
  )
}
