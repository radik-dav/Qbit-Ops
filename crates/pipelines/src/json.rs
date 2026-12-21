use std::collections::BTreeMap;

use serde_json::value::RawValue;

use crate::{Location, Result};

pub(crate) enum Json<'a> {
    Null,
    Bool(bool),
    Number(&'a str, f64),
    String(String),
    Array(Vec<Json<'a>>),
    Object(BTreeMap<String, Json<'a>>),
}

pub(crate) fn parse(input: &[u8]) -> Result<Json<'_>> {
    let mut parser = Parser {
        rest: std::str::from_utf8(input).map_err(|_| Location::default().error("invalid_utf8"))?,
    };
    let value = parser.value(&Location::default(), 0, true)?;
    if !parser.trim().is_empty() {
        return Err(syntax_error());
    }
    Ok(value)
}

fn syntax_error() -> crate::ValidationError {
    Location::default().error("invalid_json")
}

struct Parser<'a> {
    rest: &'a str,
}

impl<'a> Parser<'a> {
    fn trim(&mut self) -> &'a str {
        self.rest = self.rest.trim_start_matches([' ', '\n', '\r', '\t']);
        self.rest
    }

    fn take(&mut self, ch: char) -> bool {
        if let Some(rest) = self.trim().strip_prefix(ch) {
            self.rest = rest;
            return true;
        }
        false
    }

    fn require(&mut self, ch: char) -> Result<()> {
        self.take(ch).then_some(()).ok_or_else(syntax_error)
    }

    fn string(&mut self) -> Result<String> {
        let start = self.trim();
        if !start.starts_with('"') {
            return Err(syntax_error());
        }
        let mut strings = serde_json::Deserializer::from_str(start).into_iter::<String>();
        let string = strings
            .next()
            .and_then(std::result::Result::ok)
            .ok_or_else(syntax_error)?;
        self.rest = &start[strings.byte_offset()..];
        Ok(string)
    }

    fn value(
        &mut self,
        location: &Location<'_>,
        depth: usize,
        show_children: bool,
    ) -> Result<Json<'a>> {
        // v1 имеет фиксированную глубину. Ограничиваем рекурсию при разборе
        // некорректного ввода до обращения к доменной модели.
        if depth > 64 {
            return Err(syntax_error());
        }

        match self.trim().as_bytes().first() {
            Some(b'{') => self.object(location, depth, show_children),
            Some(b'[') => self.array(location, depth, show_children),
            Some(b'"') => self.string().map(Json::String),
            _ => self.atom(location),
        }
    }

    fn object(
        &mut self,
        location: &Location<'_>,
        depth: usize,
        show_children: bool,
    ) -> Result<Json<'a>> {
        self.require('{')?;
        let mut object = BTreeMap::new();
        if !self.take('}') {
            loop {
                let key = self.string()?;
                self.require(':')?;
                let child = show_children && known_key(&key);
                let next = if child {
                    location.child(&key)
                } else {
                    location.clone()
                };
                if object.contains_key(&key) {
                    return Err(next.error("duplicate_key"));
                }
                let value = self.value(&next, depth + 1, child && key != "default")?;
                object.insert(key, value);
                if self.take('}') {
                    break;
                }
                self.require(',')?;
            }
        }
        Ok(Json::Object(object))
    }

    fn array(
        &mut self,
        location: &Location<'_>,
        depth: usize,
        show_children: bool,
    ) -> Result<Json<'a>> {
        self.require('[')?;
        let mut array = Vec::new();
        if !self.take(']') {
            loop {
                let next = if show_children {
                    location.index(array.len())
                } else {
                    location.clone()
                };
                let show_items = show_children && !location.path.ends_with("/command");
                array.push(self.value(&next, depth + 1, show_items)?);
                if self.take(']') {
                    break;
                }
                self.require(',')?;
            }
        }
        Ok(Json::Array(array))
    }

    fn atom(&mut self, location: &Location<'_>) -> Result<Json<'a>> {
        let rest = self.trim();
        let end = rest
            .find([' ', '\r', '\n', '\t', ',', ']', '}'])
            .unwrap_or(rest.len());
        let token = &rest[..end];
        self.rest = &rest[end..];
        match token {
            "true" => Ok(Json::Bool(true)),
            "false" => Ok(Json::Bool(false)),
            "null" => Ok(Json::Null),
            "NaN" | "Infinity" | "-Infinity" => Err(location.error("invalid_number")),
            _ if token.starts_with(['-', '0', '1', '2', '3', '4', '5', '6', '7', '8', '9']) => {
                // RawValue проверяет синтаксис без округления и позволяет
                // позже отличить целый токен от дроби или экспоненты.
                serde_json::from_str::<&RawValue>(token).map_err(|_| syntax_error())?;
                let number: f64 = token
                    .parse()
                    .map_err(|_| location.error("invalid_number"))?;
                if !number.is_finite() {
                    return Err(location.error("invalid_number"));
                }
                Ok(Json::Number(token, number))
            }
            _ => Err(syntax_error()),
        }
    }
}

fn known_key(key: &str) -> bool {
    matches!(
        key,
        "schema"
            | "steps"
            | "parameters"
            | "external_inputs"
            | "id"
            | "image"
            | "command"
            | "inputs"
            | "outputs"
            | "resources"
            | "retry"
            | "timeouts"
            | "cache"
            | "replicas"
            | "name"
            | "type"
            | "default"
            | "kind"
            | "format"
            | "source"
            | "parameter"
            | "external_input"
            | "step_output"
            | "step_id"
            | "port"
            | "cpu_millis"
            | "memory_mib"
            | "gpu"
            | "max_attempts"
            | "retry_on_command_error"
            | "startup_seconds"
            | "execution_seconds"
    )
}
