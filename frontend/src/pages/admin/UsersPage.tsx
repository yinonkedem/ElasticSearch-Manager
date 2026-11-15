import { PlusOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Form, Input, Modal, Select, Space, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useState } from 'react'

import { api, unwrap, type AdminUser, type Role } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'

const ROLE_OPTIONS: { value: Role; label: string }[] = [
  { value: 'admin', label: 'admin: everything, including applying changes to clusters' },
  { value: 'viewer', label: 'viewer: read-only access to all clusters' },
  { value: 'developer', label: 'developer: own projects and requests only' },
]

const PASSWORD_RULES = [
  { required: true, message: 'Enter a password' },
  { min: 12, message: 'At least 12 characters' },
]

type Editor = { mode: 'create' } | { mode: 'edit'; user: AdminUser } | { mode: 'password'; user: AdminUser } | null

interface UserForm {
  username?: string
  display_name?: string
  email?: string
  password?: string
  roles?: Role[]
}

export function UsersPage() {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const { user: me } = useAuth()
  const [editor, setEditor] = useState<Editor>(null)
  const [form] = Form.useForm<UserForm>()

  const users = useQuery({
    queryKey: ['admin-users'],
    queryFn: async (): Promise<AdminUser[]> => unwrap(await api.GET('/api/admin/users')),
  })

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['admin-users'] })

  const save = useMutation({
    mutationFn: async (values: UserForm): Promise<AdminUser> => {
      if (editor?.mode === 'create') {
        return unwrap(
          await api.POST('/api/admin/users', {
            body: {
              username: values.username ?? '',
              display_name: values.display_name || null,
              email: values.email || null,
              password: values.password ?? '',
              roles: values.roles ?? [],
            },
          }),
        )
      }
      if (!editor) throw new Error('No user selected')
      const body =
        editor.mode === 'edit'
          ? { display_name: values.display_name ?? '', email: values.email ?? '', roles: values.roles }
          : { password: values.password }
      return unwrap(
        await api.PATCH('/api/admin/users/{user_id}', { params: { path: { user_id: editor.user.id } }, body }),
      )
    },
    onSuccess: async () => {
      message.success(editor?.mode === 'password' ? 'Password reset; the user was signed out.' : 'Saved')
      setEditor(null)
      await refresh()
    },
  })

  const toggleDisabled = useMutation({
    mutationFn: async (user: AdminUser): Promise<AdminUser> =>
      unwrap(
        await api.PATCH('/api/admin/users/{user_id}', {
          params: { path: { user_id: user.id } },
          body: { disabled: !user.disabled },
        }),
      ),
    onSuccess: async (user) => {
      message.success(user.disabled ? `${user.username} is disabled and signed out` : `${user.username} is enabled`)
      await refresh()
    },
    onError: (err) => message.error(err.message),
  })

  function open(next: Editor) {
    save.reset()
    form.resetFields()
    if (next && next.mode === 'edit') {
      form.setFieldsValue({
        display_name: next.user.display_name ?? '',
        email: next.user.email ?? '',
        roles: next.user.roles as Role[],
      })
    } else if (next?.mode === 'create') {
      form.setFieldsValue({ roles: ['developer'] })
    }
    setEditor(next)
  }

  const columns: ColumnsType<AdminUser> = [
    {
      title: 'Username',
      dataIndex: 'username',
      render: (username: string, user) => (
        <Space>
          {username}
          {user.id === me?.id && <Tag color="blue">you</Tag>}
        </Space>
      ),
    },
    { title: 'Name', dataIndex: 'display_name' },
    {
      title: 'Roles',
      dataIndex: 'roles',
      render: (roles: string[]) => roles.map((role) => <Tag key={role}>{role}</Tag>),
    },
    { title: 'Sign-in', dataIndex: 'source', render: (source: string) => (source === 'ldap' ? 'LDAP / AD' : 'Local') },
    {
      title: 'Status',
      dataIndex: 'disabled',
      render: (disabled: boolean) => (disabled ? <Tag color="red">disabled</Tag> : <Tag color="green">active</Tag>),
    },
    {
      title: 'Last sign-in',
      dataIndex: 'last_login_at',
      render: (value: string | null) => (value ? new Date(value).toLocaleString() : 'never'),
    },
    {
      title: '',
      key: 'actions',
      render: (_, user) => (
        <Space>
          <Button size="small" onClick={() => open({ mode: 'edit', user })}>
            Edit
          </Button>
          {user.source === 'local' && (
            <Button size="small" onClick={() => open({ mode: 'password', user })}>
              Reset password
            </Button>
          )}
          <Button
            size="small"
            danger={!user.disabled}
            disabled={user.id === me?.id}
            loading={toggleDisabled.isPending && toggleDisabled.variables?.id === user.id}
            onClick={() => toggleDisabled.mutate(user)}
          >
            {user.disabled ? 'Enable' : 'Disable'}
          </Button>
        </Space>
      ),
    },
  ]

  const title =
    editor?.mode === 'create'
      ? 'Add user'
      : editor?.mode === 'edit'
        ? `Edit ${editor.user.username}`
        : editor?.mode === 'password'
          ? `Reset password for ${editor.user.username}`
          : ''

  return (
    <>
      <Space style={{ width: '100%', justifyContent: 'space-between', alignItems: 'baseline' }}>
        <Typography.Title level={2}>Users</Typography.Title>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => open({ mode: 'create' })}>
          Add user
        </Button>
      </Space>
      <Typography.Paragraph type="secondary">
        Local accounts and their roles. LDAP / Active Directory sign-in and group mapping arrive in milestone M4.
      </Typography.Paragraph>
      {users.isError && <Alert type="error" showIcon title={users.error.message} />}
      <Table<AdminUser> rowKey="id" columns={columns} dataSource={users.data} loading={users.isPending} pagination={false} />

      <Modal
        title={title}
        open={editor !== null}
        onCancel={() => setEditor(null)}
        onOk={() => form.submit()}
        okText="Save"
        confirmLoading={save.isPending}
        forceRender
      >
        {save.isError && <Alert type="error" showIcon title={save.error.message} style={{ marginBottom: 16 }} />}
        <Form<UserForm> form={form} layout="vertical" onFinish={(values) => save.mutate(values)}>
          {editor?.mode === 'create' && (
            <Form.Item
              label="Username"
              name="username"
              rules={[
                { required: true, message: 'Enter a username' },
                { pattern: /^[A-Za-z0-9._@-]{2,128}$/, message: 'Letters, digits and . _ @ - only' },
              ]}
            >
              <Input autoComplete="off" />
            </Form.Item>
          )}
          {editor?.mode !== 'password' && (
            <>
              <Form.Item label="Display name" name="display_name">
                <Input />
              </Form.Item>
              <Form.Item label="Email" name="email" rules={[{ type: 'email', message: 'Not an email address' }]}>
                <Input />
              </Form.Item>
              <Form.Item label="Roles" name="roles" rules={[{ required: true, message: 'Pick at least one role' }]}>
                <Select mode="multiple" options={ROLE_OPTIONS} />
              </Form.Item>
            </>
          )}
          {(editor?.mode === 'create' || editor?.mode === 'password') && (
            <Form.Item label={editor.mode === 'create' ? 'Password' : 'New password'} name="password" rules={PASSWORD_RULES}>
              <Input.Password autoComplete="new-password" />
            </Form.Item>
          )}
        </Form>
      </Modal>
    </>
  )
}
