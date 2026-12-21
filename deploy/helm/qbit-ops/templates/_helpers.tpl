{{- define "qbit-ops.labels" -}}
app.kubernetes.io/name: qbit-ops
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "qbit-ops.selectorLabels" -}}
app.kubernetes.io/part-of: qbit-ops
app.kubernetes.io/component: {{ .component }}
app.kubernetes.io/instance: {{ .instance }}
{{- end -}}
