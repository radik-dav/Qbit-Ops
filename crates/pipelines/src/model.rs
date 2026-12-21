use std::collections::BTreeMap;

use crate::json::Json;
use crate::proto::{self, TypeKind, parameter::DefaultValue, source::Binding};
use crate::{Limits, Location, Result, SCHEMA};

struct Object<'a> {
    fields: &'a BTreeMap<String, Json<'a>>,
    location: Location<'a>,
}

impl<'a> Object<'a> {
    fn new(value: &'a Json<'a>, location: Location<'a>, fields: &[&str]) -> Result<Self> {
        Self::with_reserved(value, location, fields, None)
    }

    fn with_reserved(
        value: &'a Json<'a>,
        mut location: Location<'a>,
        allowed: &[&str],
        reserved: Option<&str>,
    ) -> Result<Self> {
        let Json::Object(fields) = value else {
            return Err(location.error("invalid_type"));
        };
        if allowed.contains(&"id")
            && let Some(Json::String(id)) = fields.get("id")
            && !id.is_empty()
        {
            location.step_id = Some(id);
        }
        if location.step_id.is_some()
            && allowed.contains(&"name")
            && let Some(Json::String(name)) = fields.get("name")
            && !name.is_empty()
        {
            location.port = Some(name);
        }
        if let Some(reserved) = reserved.filter(|&key| fields.contains_key(key)) {
            return Err(location.child(reserved).error("reserved_field"));
        }
        if fields.keys().any(|key| !allowed.contains(&key.as_str())) {
            return Err(location.error("unknown_field"));
        }

        Ok(Self { fields, location })
    }

    fn required(&self, key: &str) -> Result<&'a Json<'a>> {
        self.fields
            .get(key)
            .ok_or_else(|| self.location.child(key).error("missing_field"))
    }

    fn string(&self, key: &str) -> Result<&'a str> {
        string(self.required(key)?, &self.location.child(key), true)
    }

    fn boolean(&self, key: &str) -> Result<bool> {
        self.fields
            .get(key)
            .map(|value| boolean(value, &self.location.child(key)))
            .transpose()
            .map(|value| value.unwrap_or(false))
    }

    fn integer(&self, key: &str, default: Option<u32>, min: u32) -> Result<u32> {
        let location = self.location.child(key);
        let value = match self.fields.get(key) {
            Some(value) => value,
            None => return default.ok_or_else(|| location.error("missing_field")),
        };
        let Json::Number(token, _) = value else {
            return Err(location.error("invalid_type"));
        };
        token
            .bytes()
            .all(|byte| byte.is_ascii_digit())
            .then(|| token.parse::<u32>().ok())
            .flatten()
            .filter(|&value| value >= min)
            .ok_or_else(|| location.error("invalid_value"))
    }

    fn list<T>(
        &self,
        key: &str,
        required: bool,
        convert: impl Fn(&'a Json<'a>, Location<'a>) -> Result<T>,
    ) -> Result<Vec<T>> {
        let location = self.location.child(key);
        let values = if required {
            Some(self.required(key)?)
        } else {
            self.fields.get(key)
        };
        match values {
            None => Ok(Vec::new()),
            Some(Json::Array(items)) if required && items.is_empty() => {
                Err(location.error("invalid_value"))
            }
            Some(Json::Array(items)) => items
                .iter()
                .enumerate()
                .map(|(index, item)| convert(item, location.index(index)))
                .collect(),
            Some(_) => Err(location.error("invalid_type")),
        }
    }

    fn kind(&self, allowed: PortKind) -> Result<proto::Type> {
        let location = self.location.child("type");
        let value = self.required("type")?;
        let object = Object::new(value, location.clone(), &["kind", "format"])?;
        let kind_location = location.child("kind");
        let kind = match object.string("kind")? {
            "bool" => TypeKind::Bool,
            "int64" => TypeKind::Int64,
            "float64" => TypeKind::Float64,
            "string" => TypeKind::String,
            "artifact" => TypeKind::Artifact,
            _ => return Err(kind_location.error("unknown_type")),
        };
        let artifact = kind == TypeKind::Artifact;
        if matches!(
            (allowed, artifact),
            (PortKind::Scalar, true) | (PortKind::Artifact, false)
        ) {
            return Err(kind_location.error("invalid_value"));
        }
        let format = if artifact {
            Some(object.string("format")?.to_owned())
        } else if object.fields.contains_key("format") {
            return Err(location.child("format").error("invalid_value"));
        } else {
            None
        };
        Ok(proto::Type {
            kind: kind as i32,
            format,
        })
    }
}

fn string<'a>(value: &'a Json<'_>, location: &Location<'_>, nonempty: bool) -> Result<&'a str> {
    let Json::String(text) = value else {
        return Err(location.error("invalid_type"));
    };
    if nonempty && text.is_empty() {
        return Err(location.error("invalid_value"));
    }
    Ok(text)
}

fn boolean(value: &Json<'_>, location: &Location<'_>) -> Result<bool> {
    match value {
        Json::Bool(value) => Ok(*value),
        _ => Err(location.error("invalid_type")),
    }
}

enum PortKind {
    Scalar,
    Artifact,
    Either,
}

pub(crate) fn decode(value: &Json<'_>, limits: Limits) -> Result<proto::Pipeline> {
    let root = Object::new(
        value,
        Location::default(),
        &["schema", "steps", "parameters", "external_inputs"],
    )?;
    if root.string("schema")? != SCHEMA {
        return Err(root.location.child("schema").error("unsupported_schema"));
    }
    Ok(proto::Pipeline {
        schema: SCHEMA.to_owned(),
        parameters: root.list("parameters", false, parameter)?,
        external_inputs: root.list("external_inputs", false, port)?,
        steps: root.list("steps", true, |value, location| {
            step(value, location, limits)
        })?,
    })
}

fn parameter(value: &Json<'_>, location: Location<'_>) -> Result<proto::Parameter> {
    let object = Object::new(value, location.clone(), &["name", "type", "default"])?;
    let name = object.string("name")?.to_owned();
    let kind = object.kind(PortKind::Scalar)?;
    let default_value = object
        .fields
        .get("default")
        .map(|value| parameter_value(value, &location.child("default"), kind.kind()))
        .transpose()?;
    Ok(proto::Parameter {
        name,
        r#type: Some(kind),
        default_value,
    })
}

fn parameter_value(
    value: &Json<'_>,
    location: &Location<'_>,
    kind: TypeKind,
) -> Result<DefaultValue> {
    match kind {
        TypeKind::Bool => boolean(value, location).map(DefaultValue::BoolValue),
        TypeKind::Int64 => {
            let text = string(value, location, false)?;
            text.parse::<i64>()
                .ok()
                .filter(|number| number.to_string() == text)
                .map(DefaultValue::Int64Value)
                .ok_or_else(|| location.error("invalid_value"))
        }
        TypeKind::Float64 => match value {
            Json::Number(_, number) => Ok(DefaultValue::Float64Value(*number)),
            _ => Err(location.error("invalid_type")),
        },
        TypeKind::String => {
            string(value, location, false).map(|text| DefaultValue::StringValue(text.to_owned()))
        }
        _ => unreachable!("checked scalar type"),
    }
}

fn port<'a>(value: &'a Json<'a>, location: Location<'a>) -> Result<proto::Port> {
    let object = Object::new(value, location, &["name", "type"])?;
    let name = object.string("name")?;
    let kind = object.kind(PortKind::Artifact)?;
    Ok(proto::Port {
        name: name.to_owned(),
        r#type: Some(kind),
    })
}

fn input<'a>(value: &'a Json<'a>, location: Location<'a>) -> Result<proto::StepInput> {
    let object = Object::new(value, location, &["name", "type", "source"])?;
    let name = object.string("name")?;
    let kind = object.kind(PortKind::Either)?;
    let location = object.location.child("source");
    let source = Object::new(
        object.required("source")?,
        location.clone(),
        &["parameter", "external_input", "step_output"],
    )?;
    if source.fields.len() != 1 {
        return Err(location.error("invalid_source"));
    }
    let binding = if source.fields.contains_key("parameter") {
        Binding::Parameter(source.string("parameter")?.to_owned())
    } else if source.fields.contains_key("external_input") {
        Binding::ExternalInput(source.string("external_input")?.to_owned())
    } else {
        let output = Object::new(
            source.required("step_output")?,
            location.child("step_output"),
            &["step_id", "port"],
        )?;
        Binding::StepOutput(proto::StepOutput {
            step_id: output.string("step_id")?.to_owned(),
            port: output.string("port")?.to_owned(),
        })
    };
    Ok(proto::StepInput {
        name: name.to_owned(),
        r#type: Some(kind),
        source: Some(proto::Source {
            binding: Some(binding),
        }),
    })
}

fn step<'a>(value: &'a Json<'a>, location: Location<'a>, limits: Limits) -> Result<proto::Step> {
    let object = Object::with_reserved(
        value,
        location,
        &[
            "id",
            "image",
            "command",
            "inputs",
            "outputs",
            "resources",
            "retry",
            "timeouts",
            "cache",
        ],
        Some("replicas"),
    )?;
    let id = object.string("id")?;
    Ok(proto::Step {
        id: id.to_owned(),
        image: object.string("image")?.to_owned(),
        command: object.list("command", true, |value, location| {
            string(value, &location, location.path.ends_with("/0")).map(str::to_owned)
        })?,
        inputs: object.list("inputs", false, input)?,
        outputs: object.list("outputs", false, port)?,
        resources: Some(resources(&object, limits)?),
        retry: Some(retry(&object)?),
        timeouts: Some(timeouts(&object)?),
        cache: object.boolean("cache")?,
    })
}

fn resources(step: &Object<'_>, limits: Limits) -> Result<proto::Resources> {
    let location = step.location.child("resources");
    let object = Object::new(
        step.required("resources")?,
        location.clone(),
        &["cpu_millis", "memory_mib", "gpu"],
    )?;
    let cpu_millis = object.integer("cpu_millis", None, 1)?;
    let memory_mib = object.integer("memory_mib", None, 1)?;
    let gpu = object.integer("gpu", Some(0), 0)?;
    for (field, value, limit) in [
        ("cpu_millis", cpu_millis, limits.cpu_millis),
        ("memory_mib", memory_mib, limits.memory_mib),
        ("gpu", gpu, limits.gpu),
    ] {
        if value > limit {
            return Err(location.child(field).error("resource_limit"));
        }
    }
    Ok(proto::Resources {
        cpu_millis,
        memory_mib,
        gpu,
    })
}

fn retry(step: &Object<'_>) -> Result<proto::Retry> {
    let Some(value) = step.fields.get("retry") else {
        return Ok(proto::Retry {
            max_attempts: 1,
            retry_on_command_error: false,
        });
    };
    let object = Object::new(
        value,
        step.location.child("retry"),
        &["max_attempts", "retry_on_command_error"],
    )?;
    Ok(proto::Retry {
        max_attempts: object.integer("max_attempts", Some(1), 1)?,
        retry_on_command_error: object.boolean("retry_on_command_error")?,
    })
}

fn timeouts(step: &Object<'_>) -> Result<proto::Timeouts> {
    let object = Object::new(
        step.required("timeouts")?,
        step.location.child("timeouts"),
        &["startup_seconds", "execution_seconds"],
    )?;
    Ok(proto::Timeouts {
        startup_seconds: object.integer("startup_seconds", None, 1)?,
        execution_seconds: object.integer("execution_seconds", None, 1)?,
    })
}
