import { DeleteOutlined, MinusCircleOutlined, PlusOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { useMutation } from '@tanstack/react-query'
import {
  Alert,
  App,
  Button,
  Card,
  Checkbox,
  Flex,
  Form,
  type FormInstance,
  Input,
  InputNumber,
  Radio,
  Select,
  Switch,
  Typography,
} from 'antd'

import { api, unwrap } from '../../api/client'
import { RelatedGuides } from '../guides/shared'
import { msg, t, tOptions } from '../../i18n'

export const TIME_BASED = new Set(['logs', 'metrics', 'traces', 'events'])

const USE_CASES = [
  { value: 'logs', label: msg('Logs (application or system logs)') },
  { value: 'metrics', label: msg('Metrics (numbers measured over time)') },
  { value: 'traces', label: msg('Traces (APM spans)') },
  { value: 'events', label: msg('Events (security, audit, business events)') },
  { value: 'search', label: msg('Search (full-text search over documents)') },
  { value: 'entity', label: msg('Records (customers, products: looked up and updated)') },
  { value: 'vector', label: msg('Vectors (semantic or similarity search)') },
]
const FIELD_TYPES = [
  'keyword', 'text', 'match_only_text', 'wildcard', 'long', 'integer', 'double', 'float', 'scaled_float',
  'boolean', 'date', 'ip', 'geo_point', 'object', 'nested', 'flattened', 'dense_vector',
].map((type) => ({ value: type, label: type }))
const FIELD_USES = [
  { value: 'filter', label: msg('filter, sort, aggregate') },
  { value: 'search', label: msg('full-text search') },
  { value: 'both', label: msg('both') },
  { value: 'display', label: msg('only shown') },
]
const CONTAINERS = new Set(['object', 'nested'])
const INGEST = [
  { value: 'application', label: msg('Our application (an Elasticsearch client)') },
  { value: 'logstash', label: msg('Logstash') },
  { value: 'beats', label: msg('Beats / Elastic Agent') },
  { value: 'kafka', label: msg('Kafka Connect') },
  { value: 'fluent_bit', label: msg('Fluent Bit') },
  { value: 'other', label: msg('Other') },
]
const QUERY_TYPES = [
  { value: 'full_text', label: msg('Full-text search') },
  { value: 'filters', label: msg('Filters') },
  { value: 'aggregations', label: msg('Aggregations (counts, sums, charts)') },
  { value: 'sorting', label: msg('Sorting') },
  { value: 'knn', label: msg('Vector (kNN)') },
  { value: 'exports', label: msg('Exports (reading many documents)') },
]

export const NEW_DATASET = {
  name: '',
  use_case: 'logs',
  timestamp_field: '@timestamp',
  updates: false,
  schema_stability: 'evolving',
  ingest: 'application',
  retention_days: 30,
  growth_pct: 20,
  latency: 'interactive',
  fields: [],
  query_types: [],
}

/** One dataset of a request: what it is, its fields (from a sample document), its volume and its queries. */
export function DatasetEditor({
  form,
  name,
  onRemove,
  locked = [],
}: {
  form: FormInstance
  name: number
  onRemove: () => void
  locked?: string[] // a change request: datasets already set up (their name stays, they cannot be removed)
}) {
  const { message } = App.useApp()
  const path = (key: string) => ['datasets', name, key]
  const useCase = Form.useWatch(path('use_case'), form) as string | undefined
  const updates = Form.useWatch(path('updates'), form) as boolean | undefined
  const datasetName = Form.useWatch(path('name'), form) as string | undefined
  const isSetUp = Boolean(datasetName && locked.includes(datasetName))
  const ingest = Form.useWatch(path('ingest'), form) as string | undefined
  const timeBased = TIME_BASED.has(useCase ?? 'logs') && !updates

  const infer = useMutation({
    mutationFn: async () => {
      const sample = (form.getFieldValue(path('sample')) as string | undefined) ?? ''
      return unwrap(
        await api.POST('/api/onboarding/infer', {
          body: { sample, use_case: (useCase ?? 'logs') as 'logs' },
        }),
      )
    },
    onSuccess: (result) => {
      form.setFieldValue(path('fields'), result.fields)
      form.setFieldValue(path('avg_doc_bytes'), result.avg_doc_bytes)
      void message.success(t('{count} fields found. Check each type and use.', { count: result.fields.length }))
    },
  })

  return (
    <Card
      size="small"
      data-tour="dataset"
      title={t('Dataset {value}', { value: datasetName || name + 1 })}
      extra={
        isSetUp ? (
          <Typography.Text type="secondary">{t('set up')}</Typography.Text>
        ) : (
          <Button type="text" danger icon={<DeleteOutlined />} onClick={onRemove}>{t('Remove')}</Button>
        )
      }
    >
      <Flex gap={12} wrap>
        <Form.Item
          label={t('Name')}
          name={[name, 'name']}
          style={{ width: 200 }}
          rules={[{ pattern: /^[a-z0-9][a-z0-9_]{0,39}$/, message: t('Lowercase letters, digits and _') }]}
          extra={t('Part of the index name')}
        >
          <Input placeholder={t('orders')} disabled={isSetUp} />
        </Form.Item>
        <Form.Item label={t('What kind of data')} name={[name, 'use_case']} style={{ flex: 1, minWidth: 260 }}>
          <Select options={tOptions(USE_CASES)} />
        </Form.Item>
      </Flex>
      <Form.Item label={t('What it holds')} name={[name, 'description']}>
        <Input.TextArea rows={2} placeholder={t('One document per order event of the checkout service')} />
      </Form.Item>
      <Flex gap={24} wrap>
        <Form.Item
          label={t('Documents are changed or deleted by id later')}
          name={[name, 'updates']}
          valuePropName="checked"
        >
          <Switch />
        </Form.Item>
        {timeBased && (
          <Form.Item label={t('Time field')} name={[name, 'timestamp_field']} style={{ width: 200 }}>
            <Input placeholder={t('@timestamp')} />
          </Form.Item>
        )}
        <Form.Item label={t('New fields over time')} name={[name, 'schema_stability']}>
          <Radio.Group
            options={[
              { value: 'fixed', label: t('Never: reject unknown fields') },
              { value: 'evolving', label: t('Sometimes: add them') },
              { value: 'free', label: t('Often (free-form keys): keep, do not index') },
            ]}
          />
        </Form.Item>
      </Flex>

      <Typography.Title level={5}>{t('Fields')}</Typography.Title>
      <Form.Item
        name={[name, 'sample']}
        label={t('One example document (JSON)')}
        extra={t('Paste a real-looking document without real personal data. ES Manager reads the fields from it.')}
      >
        <Input.TextArea data-tour="dataset-sample" rows={5} spellCheck={false} style={{ fontFamily: 'monospace' }} placeholder={t('{"@timestamp": "2026-11-17T10:00:00Z", "message": "..."}')} />
      </Form.Item>
      <Button icon={<ThunderboltOutlined />} loading={infer.isPending} onClick={() => infer.mutate()} style={{ marginBottom: 12 }}>{t('Fill in the fields from the example')}</Button>
      {infer.isError && <Alert type="error" showIcon title={infer.error.message} style={{ marginBottom: 12 }} />}
      <Form.List name={[name, 'fields']}>
        {(fields, { add, remove }) => (
          <Flex vertical gap={6} style={{ marginBottom: 16 }} data-tour="dataset-fields">
            {fields.length > 0 && (
              <Flex gap={8} style={{ fontSize: 12 }}>
                <Typography.Text type="secondary" style={{ width: 220 }}>{t('Field')}</Typography.Text>
                <Typography.Text type="secondary" style={{ width: 160 }}>{t('Type')}</Typography.Text>
                <Typography.Text type="secondary" style={{ width: 240 }}>{t('Used for')}</Typography.Text>
              </Flex>
            )}
            {fields.map((field) => (
              <Flex key={field.key} gap={8} align="center" wrap>
                <Form.Item name={[field.name, 'path']} noStyle rules={[{ required: true, message: t('Field name') }]}>
                  <Input placeholder={t('order.id')} style={{ width: 220 }} aria-label={t('Field name')} />
                </Form.Item>
                <Form.Item name={[field.name, 'type']} noStyle initialValue="keyword">
                  <Select options={FIELD_TYPES} style={{ width: 160 }} aria-label={t('Field type')} />
                </Form.Item>
                <Form.Item noStyle dependencies={[['datasets', name, 'fields', field.name, 'type']]}>
                  {() =>
                    CONTAINERS.has(form.getFieldValue(['datasets', name, 'fields', field.name, 'type']) as string) ? (
                      <Typography.Text type="secondary" style={{ width: 240 }}>{t('holds the fields below')}</Typography.Text>
                    ) : (
                      <Form.Item name={[field.name, 'use']} noStyle initialValue="filter">
                        <Select options={tOptions(FIELD_USES)} style={{ width: 240 }} aria-label={t('Field use')} />
                      </Form.Item>
                    )
                  }
                </Form.Item>
                {useCase === 'metrics' && (
                  <Form.Item name={[field.name, 'dimension']} noStyle valuePropName="checked">
                    <Checkbox>{t('names a series')}</Checkbox>
                  </Form.Item>
                )}
                <MinusCircleOutlined onClick={() => remove(field.name)} aria-label={t('Remove field')} />
              </Flex>
            ))}
            <Button icon={<PlusOutlined />} onClick={() => add({ type: 'keyword', use: 'filter', dimension: false })} style={{ alignSelf: 'flex-start' }}>{t('Add a field')}</Button>
          </Flex>
        )}
      </Form.List>

      <Typography.Title level={5}>{t('How much')}</Typography.Title>
      <Flex gap={12} wrap data-tour="dataset-volume">
        {timeBased ? (
          <>
            <Form.Item label={t('Documents per day')} name={[name, 'docs_per_day']}>
              <InputNumber min={0} style={{ width: 170 }} placeholder="2000000" />
            </Form.Item>
            <Form.Item label={t('or GB per day')} name={[name, 'gb_per_day']}>
              <InputNumber min={0} style={{ width: 120 }} />
            </Form.Item>
            <Form.Item label={t('Busiest second (documents)')} name={[name, 'peak_docs_per_second']}>
              <InputNumber min={0} style={{ width: 170 }} />
            </Form.Item>
            <Form.Item label={t('Keep for (days)')} name={[name, 'retention_days']}>
              <InputNumber min={1} max={3650} style={{ width: 120 }} />
            </Form.Item>
            <Form.Item label={t('Searched often for (days)')} name={[name, 'hot_days']} extra={t('Older data can move to cheaper nodes')}>
              <InputNumber min={1} max={3650} style={{ width: 120 }} />
            </Form.Item>
          </>
        ) : (
          <>
            <Form.Item label={t('Documents in total')} name={[name, 'total_docs']}>
              <InputNumber min={0} style={{ width: 170 }} />
            </Form.Item>
            <Form.Item label={t('or GB in total')} name={[name, 'total_gb']}>
              <InputNumber min={0} style={{ width: 120 }} />
            </Form.Item>
          </>
        )}
        <Form.Item label={t('Growth in a year (%)')} name={[name, 'growth_pct']}>
          <InputNumber min={0} max={1000} style={{ width: 120 }} />
        </Form.Item>
        <Form.Item label={t('Average document (bytes)')} name={[name, 'avg_doc_bytes']} extra={t('From the example')}>
          <InputNumber min={1} style={{ width: 140 }} />
        </Form.Item>
        <Flex gap={12} wrap data-tour="dataset-ingest">
          <Form.Item label={t('Written by')} name={[name, 'ingest']}>
            <Select options={tOptions(INGEST)} style={{ width: 260 }} />
          </Form.Item>
          <RelatedGuides tags={ingest ? [ingest] : []} title={t('Guides for writing this way')} />
        </Flex>
      </Flex>

      <Typography.Title level={5}>{t('Searches')}</Typography.Title>
      <Flex gap={12} wrap>
        <Form.Item label={t('Searches per minute')} name={[name, 'searches_per_minute']}>
          <InputNumber min={0} style={{ width: 150 }} />
        </Form.Item>
        <Form.Item label={t('Answers needed')} name={[name, 'latency']}>
          <Radio.Group
            options={[
              { value: 'interactive', label: t('In a second (people wait)') },
              { value: 'batch', label: t('Later is fine (reports, jobs)') },
            ]}
          />
        </Form.Item>
      </Flex>
      <Form.Item label={t('Kinds of searches')} name={[name, 'query_types']}>
        <Checkbox.Group options={tOptions(QUERY_TYPES)} />
      </Form.Item>
    </Card>
  )
}
