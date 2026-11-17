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

export const TIME_BASED = new Set(['logs', 'metrics', 'traces', 'events'])

const USE_CASES = [
  { value: 'logs', label: 'Logs (application or system logs)' },
  { value: 'metrics', label: 'Metrics (numbers measured over time)' },
  { value: 'traces', label: 'Traces (APM spans)' },
  { value: 'events', label: 'Events (security, audit, business events)' },
  { value: 'search', label: 'Search (full-text search over documents)' },
  { value: 'entity', label: 'Records (customers, products: looked up and updated)' },
  { value: 'vector', label: 'Vectors (semantic or similarity search)' },
]
const FIELD_TYPES = [
  'keyword', 'text', 'match_only_text', 'wildcard', 'long', 'integer', 'double', 'float', 'scaled_float',
  'boolean', 'date', 'ip', 'geo_point', 'object', 'nested', 'flattened', 'dense_vector',
].map((t) => ({ value: t, label: t }))
const FIELD_USES = [
  { value: 'filter', label: 'filter, sort, aggregate' },
  { value: 'search', label: 'full-text search' },
  { value: 'both', label: 'both' },
  { value: 'display', label: 'only shown' },
]
const CONTAINERS = new Set(['object', 'nested'])
const INGEST = [
  { value: 'application', label: 'Our application (an Elasticsearch client)' },
  { value: 'logstash', label: 'Logstash' },
  { value: 'beats', label: 'Beats / Elastic Agent' },
  { value: 'kafka', label: 'Kafka Connect' },
  { value: 'fluent_bit', label: 'Fluent Bit' },
  { value: 'other', label: 'Other' },
]
const QUERY_TYPES = [
  { value: 'full_text', label: 'Full-text search' },
  { value: 'filters', label: 'Filters' },
  { value: 'aggregations', label: 'Aggregations (counts, sums, charts)' },
  { value: 'sorting', label: 'Sorting' },
  { value: 'knn', label: 'Vector (kNN)' },
  { value: 'exports', label: 'Exports (reading many documents)' },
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
export function DatasetEditor({ form, name, onRemove }: { form: FormInstance; name: number; onRemove: () => void }) {
  const { message } = App.useApp()
  const path = (key: string) => ['datasets', name, key]
  const useCase = Form.useWatch(path('use_case'), form) as string | undefined
  const updates = Form.useWatch(path('updates'), form) as boolean | undefined
  const datasetName = Form.useWatch(path('name'), form) as string | undefined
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
      void message.success(`${result.fields.length} fields found. Check each type and use.`)
    },
  })

  return (
    <Card
      size="small"
      title={`Dataset ${datasetName || name + 1}`}
      extra={
        <Button type="text" danger icon={<DeleteOutlined />} onClick={onRemove}>
          Remove
        </Button>
      }
    >
      <Flex gap={12} wrap>
        <Form.Item
          label="Name"
          name={[name, 'name']}
          style={{ width: 200 }}
          rules={[{ pattern: /^[a-z0-9][a-z0-9_]{0,39}$/, message: 'Lowercase letters, digits and _' }]}
          extra="Part of the index name"
        >
          <Input placeholder="orders" />
        </Form.Item>
        <Form.Item label="What kind of data" name={[name, 'use_case']} style={{ flex: 1, minWidth: 260 }}>
          <Select options={USE_CASES} />
        </Form.Item>
      </Flex>
      <Form.Item label="What it holds" name={[name, 'description']}>
        <Input.TextArea rows={2} placeholder="One document per order event of the checkout service" />
      </Form.Item>
      <Flex gap={24} wrap>
        <Form.Item
          label="Documents are changed or deleted by id later"
          name={[name, 'updates']}
          valuePropName="checked"
        >
          <Switch />
        </Form.Item>
        {timeBased && (
          <Form.Item label="Time field" name={[name, 'timestamp_field']} style={{ width: 200 }}>
            <Input placeholder="@timestamp" />
          </Form.Item>
        )}
        <Form.Item label="New fields over time" name={[name, 'schema_stability']}>
          <Radio.Group
            options={[
              { value: 'fixed', label: 'Never: reject unknown fields' },
              { value: 'evolving', label: 'Sometimes: add them' },
              { value: 'free', label: 'Often (free-form keys): keep, do not index' },
            ]}
          />
        </Form.Item>
      </Flex>

      <Typography.Title level={5}>Fields</Typography.Title>
      <Form.Item
        name={[name, 'sample']}
        label="One example document (JSON)"
        extra="Paste a real-looking document without real personal data. ES Manager reads the fields from it."
      >
        <Input.TextArea rows={5} spellCheck={false} style={{ fontFamily: 'monospace' }} placeholder='{"@timestamp": "2026-11-17T10:00:00Z", "message": "..."}' />
      </Form.Item>
      <Button icon={<ThunderboltOutlined />} loading={infer.isPending} onClick={() => infer.mutate()} style={{ marginBottom: 12 }}>
        Fill in the fields from the example
      </Button>
      {infer.isError && <Alert type="error" showIcon title={infer.error.message} style={{ marginBottom: 12 }} />}
      <Form.List name={[name, 'fields']}>
        {(fields, { add, remove }) => (
          <Flex vertical gap={6} style={{ marginBottom: 16 }}>
            {fields.length > 0 && (
              <Flex gap={8} style={{ fontSize: 12 }}>
                <Typography.Text type="secondary" style={{ width: 220 }}>Field</Typography.Text>
                <Typography.Text type="secondary" style={{ width: 160 }}>Type</Typography.Text>
                <Typography.Text type="secondary" style={{ width: 240 }}>Used for</Typography.Text>
              </Flex>
            )}
            {fields.map((field) => (
              <Flex key={field.key} gap={8} align="center" wrap>
                <Form.Item name={[field.name, 'path']} noStyle rules={[{ required: true, message: 'Field name' }]}>
                  <Input placeholder="order.id" style={{ width: 220 }} aria-label="Field name" />
                </Form.Item>
                <Form.Item name={[field.name, 'type']} noStyle initialValue="keyword">
                  <Select options={FIELD_TYPES} style={{ width: 160 }} aria-label="Field type" />
                </Form.Item>
                <Form.Item noStyle dependencies={[['datasets', name, 'fields', field.name, 'type']]}>
                  {() =>
                    CONTAINERS.has(form.getFieldValue(['datasets', name, 'fields', field.name, 'type']) as string) ? (
                      <Typography.Text type="secondary" style={{ width: 240 }}>
                        holds the fields below
                      </Typography.Text>
                    ) : (
                      <Form.Item name={[field.name, 'use']} noStyle initialValue="filter">
                        <Select options={FIELD_USES} style={{ width: 240 }} aria-label="Field use" />
                      </Form.Item>
                    )
                  }
                </Form.Item>
                {useCase === 'metrics' && (
                  <Form.Item name={[field.name, 'dimension']} noStyle valuePropName="checked">
                    <Checkbox>names a series</Checkbox>
                  </Form.Item>
                )}
                <MinusCircleOutlined onClick={() => remove(field.name)} aria-label="Remove field" />
              </Flex>
            ))}
            <Button icon={<PlusOutlined />} onClick={() => add({ type: 'keyword', use: 'filter', dimension: false })} style={{ alignSelf: 'flex-start' }}>
              Add a field
            </Button>
          </Flex>
        )}
      </Form.List>

      <Typography.Title level={5}>How much</Typography.Title>
      <Flex gap={12} wrap>
        {timeBased ? (
          <>
            <Form.Item label="Documents per day" name={[name, 'docs_per_day']}>
              <InputNumber min={0} style={{ width: 170 }} placeholder="2000000" />
            </Form.Item>
            <Form.Item label="or GB per day" name={[name, 'gb_per_day']}>
              <InputNumber min={0} style={{ width: 120 }} />
            </Form.Item>
            <Form.Item label="Busiest second (documents)" name={[name, 'peak_docs_per_second']}>
              <InputNumber min={0} style={{ width: 170 }} />
            </Form.Item>
            <Form.Item label="Keep for (days)" name={[name, 'retention_days']}>
              <InputNumber min={1} max={3650} style={{ width: 120 }} />
            </Form.Item>
            <Form.Item label="Searched often for (days)" name={[name, 'hot_days']} extra="Older data can move to cheaper nodes">
              <InputNumber min={1} max={3650} style={{ width: 120 }} />
            </Form.Item>
          </>
        ) : (
          <>
            <Form.Item label="Documents in total" name={[name, 'total_docs']}>
              <InputNumber min={0} style={{ width: 170 }} />
            </Form.Item>
            <Form.Item label="or GB in total" name={[name, 'total_gb']}>
              <InputNumber min={0} style={{ width: 120 }} />
            </Form.Item>
          </>
        )}
        <Form.Item label="Growth in a year (%)" name={[name, 'growth_pct']}>
          <InputNumber min={0} max={1000} style={{ width: 120 }} />
        </Form.Item>
        <Form.Item label="Average document (bytes)" name={[name, 'avg_doc_bytes']} extra="From the example">
          <InputNumber min={1} style={{ width: 140 }} />
        </Form.Item>
        <Form.Item label="Written by" name={[name, 'ingest']}>
          <Select options={INGEST} style={{ width: 260 }} />
        </Form.Item>
      </Flex>

      <Typography.Title level={5}>Searches</Typography.Title>
      <Flex gap={12} wrap>
        <Form.Item label="Searches per minute" name={[name, 'searches_per_minute']}>
          <InputNumber min={0} style={{ width: 150 }} />
        </Form.Item>
        <Form.Item label="Answers needed" name={[name, 'latency']}>
          <Radio.Group
            options={[
              { value: 'interactive', label: 'In a second (people wait)' },
              { value: 'batch', label: 'Later is fine (reports, jobs)' },
            ]}
          />
        </Form.Item>
      </Flex>
      <Form.Item label="Kinds of searches" name={[name, 'query_types']}>
        <Checkbox.Group options={QUERY_TYPES} />
      </Form.Item>
    </Card>
  )
}
