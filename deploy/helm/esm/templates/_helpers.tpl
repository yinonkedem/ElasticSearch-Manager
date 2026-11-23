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

{{/* The part's key in postgresql.existingSecret, or nothing when the part is given in the values. */}}
{{- define "esm.databaseSecretKey" -}}
{{- $db := .root.Values.postgresql -}}
{{- if $db.existingSecret -}}{{- get $db.secretKeys .part | default "" -}}{{- end -}}
{{- end -}}

{{/* The file of the CA that signed your PostgreSQL's certificate, when the portal checks it. */}}
{{- define "esm.databaseCA" -}}
{{- if .Values.postgresql.caSecret -}}
/etc/esm/database/ca.crt
{{- else if and (has .Values.postgresql.sslMode (list "verify-ca" "verify-full")) (include "esm.caConfigMap" .) -}}
/etc/esm/ca/ca.crt
{{- end -}}
{{- end -}}

{{/* Environment shared by every ES Manager container: settings from the ConfigMap, secrets by key. */}}
{{- define "esm.env" -}}
envFrom:
  - configMapRef:
      name: {{ include "esm.fullname" . }}
env:
{{- /* Your PostgreSQL, part by part: from postgresql.existingSecret, or the values (the password from esm-app). */}}
{{- $names := dict "host" "ESM_DATABASE_HOST" "port" "ESM_DATABASE_PORT" "database" "ESM_DATABASE_NAME" "username" "ESM_DATABASE_USER" "password" "ESM_DATABASE_PASSWORD" }}
{{- range $part := list "host" "port" "database" "username" "password" }}
{{- $key := include "esm.databaseSecretKey" (dict "root" $ "part" $part) }}
  - name: {{ get $names $part }}
{{- if $key }}
    valueFrom: { secretKeyRef: { name: {{ $.Values.postgresql.existingSecret }}, key: {{ $key }} } }
{{- else if eq $part "password" }}
    valueFrom: { secretKeyRef: { name: {{ include "esm.secretName" $ }}, key: ESM_DATABASE_PASSWORD } }
{{- else }}
    value: {{ get $.Values.postgresql $part | toString | quote }}
{{- end }}
{{- end }}
{{- with .Values.postgresql.sslMode }}
  - name: PGSSLMODE
    value: {{ . | quote }}
{{- end }}
{{- with include "esm.databaseCA" . }}
  - name: PGSSLROOTCERT
    value: {{ . }}
{{- end }}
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

{{/* Init container: waits for your PostgreSQL, applies migrations (serialized by an advisory lock), creates the first admin. */}}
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

{{/* CA certificates: the organization's (clusters), and your PostgreSQL's when it is checked. */}}
{{- define "esm.caMount" -}}
{{- if include "esm.caConfigMap" . }}
- { name: ca-bundle, mountPath: /etc/esm/ca, readOnly: true }
{{- end }}
{{- if .Values.postgresql.caSecret }}
- { name: database-ca, mountPath: /etc/esm/database, readOnly: true }
{{- end }}
{{- end -}}

{{- define "esm.caVolume" -}}
{{- if include "esm.caConfigMap" . }}
- name: ca-bundle
  configMap: { name: {{ include "esm.caConfigMap" . }} }
{{- end }}
{{- if .Values.postgresql.caSecret }}
- name: database-ca
  secret:
    secretName: {{ .Values.postgresql.caSecret }}
    items: [{ key: {{ .Values.postgresql.caKey | quote }}, path: ca.crt }]
{{- end }}
{{- end -}}

{{/*
Where the portal's pods may connect, when networkPolicy.egressTo limits it: DNS and the database's port always,
then the listed destinations (clusters, LDAPS, SMTP, a chat webhook...). Nothing when egressTo is empty.
*/}}
{{- define "esm.egress" -}}
{{- if .Values.networkPolicy.egressTo }}
egress:
  - ports:
      - { port: 53, protocol: UDP }
      - { port: 53, protocol: TCP }
  - ports:
      - { port: {{ .Values.postgresql.port }}, protocol: TCP }
  {{- toYaml .Values.networkPolicy.egressTo | nindent 2 }}
{{- end }}
{{- end }}
