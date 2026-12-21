use serde_json::{Value, json};

use crate::proto::{Pipeline, Step, Type, TypeKind, parameter::DefaultValue, source::Binding};

pub(crate) fn normalize(mut pipeline: Pipeline) -> Value {
    pipeline.steps.sort_unstable_by(|a, b| a.id.cmp(&b.id));
    pipeline
        .parameters
        .sort_unstable_by(|a, b| a.name.cmp(&b.name));
    pipeline
        .external_inputs
        .sort_unstable_by(|a, b| a.name.cmp(&b.name));

    let parameters = pipeline
        .parameters
        .into_iter()
        .map(|parameter| {
            let mut object = json!({
                "name": parameter.name,
                "type": data_type(parameter.r#type.as_ref().expect("validated type")),
            });
            if let Some(value) = parameter.default_value {
                object["default"] = match value {
                    DefaultValue::BoolValue(value) => json!(value),
                    DefaultValue::Int64Value(value) => json!(value.to_string()),
                    DefaultValue::Float64Value(value) => json!(value),
                    DefaultValue::StringValue(value) => json!(value),
                };
            }
            object
        })
        .collect::<Vec<_>>();

    let external_inputs = pipeline.external_inputs.into_iter()
        .map(|port| json!({"name": port.name, "type": data_type(port.r#type.as_ref().expect("validated type"))}))
        .collect::<Vec<_>>();

    json!({
        "schema": pipeline.schema,
        "steps": pipeline.steps.into_iter().map(step).collect::<Vec<_>>(),
        "parameters": parameters,
        "external_inputs": external_inputs,
    })
}

fn step(mut step: Step) -> Value {
    step.inputs.sort_unstable_by(|a, b| a.name.cmp(&b.name));
    step.outputs.sort_unstable_by(|a, b| a.name.cmp(&b.name));

    let inputs = step
        .inputs
        .into_iter()
        .map(|input| {
            let binding = input
                .source
                .and_then(|source| source.binding)
                .expect("validated source");
            let source = match binding {
                Binding::Parameter(name) => json!({"parameter": name}),
                Binding::ExternalInput(name) => json!({"external_input": name}),
                Binding::StepOutput(output) => {
                    json!({"step_output": {"step_id": output.step_id, "port": output.port}})
                }
            };
            json!({
                "name": input.name,
                "type": data_type(input.r#type.as_ref().expect("validated type")),
                "source": source,
            })
        })
        .collect::<Vec<_>>();

    let outputs = step.outputs.into_iter()
        .map(|port| json!({"name": port.name, "type": data_type(port.r#type.as_ref().expect("validated type"))}))
        .collect::<Vec<_>>();
    let resources = step.resources.expect("validated resources");
    let retry = step.retry.expect("normalized retry");
    let timeouts = step.timeouts.expect("validated timeouts");
    json!({
        "id": step.id,
        "image": step.image,
        "command": step.command,
        "inputs": inputs,
        "outputs": outputs,
        "resources": {
            "cpu_millis": resources.cpu_millis,
            "memory_mib": resources.memory_mib,
            "gpu": resources.gpu,
        },
        "retry": {
            "max_attempts": retry.max_attempts,
            "retry_on_command_error": retry.retry_on_command_error,
        },
        "timeouts": {
            "startup_seconds": timeouts.startup_seconds,
            "execution_seconds": timeouts.execution_seconds,
        },
        "cache": step.cache,
    })
}

fn data_type(value: &Type) -> Value {
    let kind = match value.kind() {
        TypeKind::Bool => "bool",
        TypeKind::Int64 => "int64",
        TypeKind::Float64 => "float64",
        TypeKind::String => "string",
        TypeKind::Artifact => "artifact",
        TypeKind::Unspecified => unreachable!("validated type"),
    };

    match &value.format {
        Some(format) => json!({"kind": kind, "format": format}),
        None => json!({"kind": kind}),
    }
}
