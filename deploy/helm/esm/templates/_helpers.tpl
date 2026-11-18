{{- define "esm.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "esm.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "esm.selectorLabels" -}}
app.kubernetes.io/name: {{ include "esm.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "esm.labels" -}}
{{ include "esm.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" }}
{{- end -}}

{{/* registry/repository:tag or registry/repository@digest */}}
{{- define "esm.imageRef" -}}
{{- $repo := .image.repository -}}
{{- if .image.registry -}}{{- $repo = printf "%s/%s" (trimSuffix "/" .image.registry) .image.repository -}}{{- end -}}
{{- if .image.digest -}}
{{- printf "%s@%s" $repo .image.digest -}}
{{- else -}}
{{- printf "%s:%s" $repo (toString (default .defaultTag .image.tag)) -}}
{{- end -}}
{{- end -}}

{{- define "esm.image" -}}
{{- include "esm.imageRef" (dict "image" .Values.image "defaultTag" .Chart.AppVersion) -}}
{{- end -}}

{{- define "esm.postgresqlImage" -}}
{{- include "esm.imageRef" (dict "image" .Values.postgresql.image "defaultTag" "17") -}}
{{- end -}}

{{- define "esm.secretName" -}}
{{- default (printf "%s-app" (include "esm.fullname" .)) .Values.secrets.existingSecret -}}
{{- end -}}

{{- define "esm.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "esm.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{- define "esm.postgresqlHost" -}}
{{- printf "%s-postgresql" (include "esm.fullname" .) -}}
{{- end -}}

{{/* Environment shared by every ES Manager container: settings from the ConfigMap, secrets by key. */}}
{{- define "esm.env" -}}
envFrom:
  - configMapRef:
      name: {{ include "esm.fullname" . }}
env:
  - name: ESM_DATABASE_URL
    valueFrom: { secretKeyRef: { name: {{ include "esm.secretName" . }}, key: ESM_DATABASE_URL } }
  - name: ESM_MASTER_KEYS
    valueFrom: { secretKeyRef: { name: {{ include "esm.secretName" . }}, key: ESM_MASTER_KEYS } }
{{- if include "esm.caConfigMap" . }}
  - name: ESM_CA_BUNDLE
    value: /etc/esm/ca/ca.crt
{{- end }}
{{- with .Values.config.extraEnv }}
{{ toYaml . | indent 2 }}
{{- end }}
{{- end -}}

{{/* Init container: waits for PostgreSQL, applies migrations (serialized by an advisory lock), creates the first admin. */}}
{{- define "esm.migrateInitContainer" -}}
- name: migrate
  image: {{ include "esm.image" . }}
  imagePullPolicy: {{ .Values.image.pullPolicy }}
  args: ["migrate", "--wait-for-db", "300"]
  {{- include "esm.env" . | nindent 2 }}
    - name: ESM_BOOTSTRAP_ADMIN_PASSWORD
      valueFrom: { secretKeyRef: { name: {{ include "esm.secretName" . }}, key: ESM_BOOTSTRAP_ADMIN_PASSWORD, optional: true } }
  securityContext: {{- toYaml .Values.containerSecurityContext | nindent 4 }}
  resources: {{- toYaml .Values.migrate.resources | nindent 4 }}
  volumeMounts:
    - { name: tmp, mountPath: /tmp }
    {{- include "esm.caMount" . | nindent 4 }}
{{- end -}}


{{/* The ConfigMap holding the organization CA bundle, if any. */}}
{{- define "esm.caConfigMap" -}}
{{- if .Values.caBundle.existingConfigMap -}}
{{- .Values.caBundle.existingConfigMap -}}
{{- else if .Values.caBundle.pem -}}
{{- printf "%s-ca" (include "esm.fullname" .) -}}
{{- end -}}
{{- end -}}

{{- define "esm.caMount" -}}
{{- if include "esm.caConfigMap" . }}
- { name: ca-bundle, mountPath: /etc/esm/ca, readOnly: true }
{{- end }}
{{- end -}}

{{- define "esm.caVolume" -}}
{{- if include "esm.caConfigMap" . }}
- name: ca-bundle
  configMap: { name: {{ include "esm.caConfigMap" . }} }
{{- end }}
{{- end -}}

{{/*
Where the portal's pods may connect, when networkPolicy.egressTo limits it: DNS and the bundled PostgreSQL always,
then the listed destinations (clusters, LDAPS, SMTP, a chat webhook...). Nothing when egressTo is empty.
*/}}
{{- define "esm.egress" -}}
{{- if .Values.networkPolicy.egressTo }}
egress:
  - ports:
      - { port: 53, protocol: UDP }
      - { port: 53, protocol: TCP }
  {{- if .Values.postgresql.bundled }}
  - to:
      - podSelector:
          matchLabels:
            {{- include "esm.selectorLabels" . | nindent 12 }}
            app.kubernetes.io/component: postgresql
    ports:
      - { port: 5432, protocol: TCP }
  {{- end }}
  {{- toYaml .Values.networkPolicy.egressTo | nindent 2 }}
{{- end }}
{{- end }}
