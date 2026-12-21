"""Проверка строгого JSON v1 на сгенерированных типах Protobuf."""
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import math
import re
from typing import Optional

from google.protobuf.json_format import MessageToDict
import rfc8785

from qbit.ops.pipeline.v1 import pipeline_pb2 as pb


SCHEMA = pb.DESCRIPTOR.package
KINDS = {
    "bool": pb.TYPE_KIND_BOOL,
    "int64": pb.TYPE_KIND_INT64,
    "float64": pb.TYPE_KIND_FLOAT64,
    "string": pb.TYPE_KIND_STRING,
    "artifact": pb.TYPE_KIND_ARTIFACT,
}
DEFAULT_FIELDS = {
    "bool": "bool_value",
    "int64": "int64_value",
    "float64": "float64_value",
    "string": "string_value",
}
KNOWN_KEYS = {
    "schema", "steps", "parameters", "external_inputs", "id", "image",
    "command", "inputs", "outputs", "resources", "retry", "timeouts",
    "cache", "replicas", "name", "type", "default", "kind", "format",
    "source", "parameter", "external_input", "step_output", "step_id",
    "port", "cpu_millis", "memory_mib", "gpu", "max_attempts",
    "retry_on_command_error", "startup_seconds", "execution_seconds",
}
INT64 = re.compile(r"(?:0|-?[1-9][0-9]{0,18})")
UINT32 = re.compile(r"[0-9]{1,10}")


@dataclass(frozen=True)
class Limits:
    cpu_millis: int
    memory_mib: int
    gpu: int


@dataclass(frozen=True)
class CanonicalPipeline:
    schema: str
    bytes: bytes
    sha256: str


@dataclass(frozen=True)
class Location:
    path: str = ""
    step_id: Optional[str] = None
    port: Optional[str] = None

    def child(self, segment):
        escaped = str(segment).replace("~", "~0").replace("/", "~1")
        return replace(self, path=f"{self.path}/{escaped}")

    def error(self, code):
        return ValidationError(code, self)


class ValidationError(ValueError):
    def __init__(self, code, location):
        self.code = code
        self.path = location.path
        self.step_id = location.step_id
        self.port = location.port
        super().__init__(f"{code} at {self.path!r}")


@dataclass(frozen=True)
class Number:
    token: str


@dataclass(frozen=True)
class ObjectPairs:
    pairs: list


def _read(source):
    try:
        text = source.decode("utf-8")
    except UnicodeDecodeError:
        raise Location().error("invalid_utf8") from None
    try:
        value = json.loads(
            text,
            object_pairs_hook=ObjectPairs,
            parse_int=Number,
            parse_float=Number,
            parse_constant=Number,
        )
    except (ValueError, RecursionError):
        raise Location().error("invalid_json") from None
    return _expand(value, Location())


def _expand(value, location, depth=0, show_children=True):
    if depth > 64:
        raise Location().error("invalid_json")

    if isinstance(value, ObjectPairs):
        result = {}
        for key, child in value.pairs:
            _valid_unicode(key)
            show_child = show_children and key in KNOWN_KEYS
            child_location = location.child(key) if show_child else location
            if key in result:
                raise child_location.error("duplicate_key")
            result[key] = _expand(child, child_location, depth + 1, show_child and key != "default")
        return result
    if isinstance(value, list):
        return [
            _expand(
                child,
                location.child(index) if show_children else location,
                depth + 1,
                show_children and not location.path.endswith("/command"),
            )
            for index, child in enumerate(value)
        ]
    if isinstance(value, Number) and not math.isfinite(float(value.token)):
        raise location.error("invalid_number")
    if isinstance(value, str):
        _valid_unicode(value)
    return value


def _valid_unicode(text):
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise Location().error("invalid_json") from None


class Object:
    def __init__(self, value, location, message, excluded=(), extra=()):
        if not isinstance(value, dict):
            raise location.error("invalid_type")
        fields = set(message.DESCRIPTOR.fields_by_name).difference(excluded).union(extra)
        if message is pb.Step:
            if isinstance(value.get("id"), str) and value["id"]:
                location = replace(location, step_id=value["id"])
            if "replicas" in value:
                raise location.child("replicas").error("reserved_field")
        if location.step_id is not None and "name" in fields:
            if isinstance(value.get("name"), str) and value["name"]:
                location = replace(location, port=value["name"])
        if value.keys() - fields:
            raise location.error("unknown_field")
        self.value = value
        self.location = location

    def require(self, key):
        if key not in self.value:
            raise self.location.child(key).error("missing_field")
        return self.value[key]

    def text(self, key):
        return _text(self.require(key), self.location.child(key))

    def flag(self, key):
        return _bool(self.value.get(key, False), self.location.child(key))

    def integer(self, key, *, default=None, minimum=1):
        location = self.location.child(key)
        if key not in self.value and default is not None:
            return default
        value = self.require(key)
        if not isinstance(value, Number):
            raise location.error("invalid_type")
        if not UINT32.fullmatch(value.token):
            raise location.error("invalid_value")
        number = int(value.token)
        if number < minimum or number >= 2**32:
            raise location.error("invalid_value")
        return number

    def items(self, key, convert, *, required=False):
        location = self.location.child(key)
        values = self.require(key) if required else self.value.get(key, [])
        if not isinstance(values, list):
            raise location.error("invalid_type")
        if required and not values:
            raise location.error("invalid_value")
        return [convert(child, location.child(index)) for index, child in enumerate(values)]

    def data_type(self, artifact=None):
        location = self.location.child("type")
        obj = Object(self.require("type"), location, pb.Type)
        label = obj.text("kind")
        if label not in KINDS:
            raise location.child("kind").error("unknown_type")
        kind = pb.Type(kind=KINDS[label])
        is_artifact = label == "artifact"
        if artifact is not None and is_artifact != artifact:
            raise location.child("kind").error("invalid_value")
        if is_artifact:
            kind.format = obj.text("format")
        elif "format" in obj.value:
            raise location.child("format").error("invalid_value")
        return kind


def _text(value, location, *, nonempty=True):
    if not isinstance(value, str):
        raise location.error("invalid_type")
    if nonempty and not value:
        raise location.error("invalid_value")
    return value


def _bool(value, location):
    if not isinstance(value, bool):
        raise location.error("invalid_type")
    return value


def _parameter(value, location):
    obj = Object(value, location, pb.Parameter, DEFAULT_FIELDS.values(), ("default",))
    parameter = pb.Parameter(name=obj.text("name"), type=obj.data_type(artifact=False))
    if "default" in obj.value:
        raw = obj.value["default"]
        path = location.child("default")
        kind = parameter.type.kind
        if kind == pb.TYPE_KIND_BOOL:
            parameter.bool_value = _bool(raw, path)
        elif kind == pb.TYPE_KIND_INT64:
            token = _text(raw, path, nonempty=False)
            if not INT64.fullmatch(token) or not -(2**63) <= int(token) < 2**63:
                raise path.error("invalid_value")
            parameter.int64_value = int(token)
        elif kind == pb.TYPE_KIND_FLOAT64:
            if not isinstance(raw, Number):
                raise path.error("invalid_type")
            parameter.float64_value = float(raw.token)
        else:
            parameter.string_value = _text(raw, path, nonempty=False)
    return parameter


def _port(value, location):
    obj = Object(value, location, pb.Port)
    return pb.Port(name=obj.text("name"), type=obj.data_type(artifact=True))


def _input(value, location):
    obj = Object(value, location, pb.StepInput)
    name = obj.text("name")
    kind = obj.data_type()
    location = obj.location.child("source")
    source = Object(obj.require("source"), location, pb.Source)
    if len(source.value) != 1:
        raise location.error("invalid_source")
    field = next(iter(source.value))
    if field == "step_output":
        output = Object(source.require(field), location.child(field), pb.StepOutput)
        binding = pb.StepOutput(step_id=output.text("step_id"), port=output.text("port"))
    else:
        binding = source.text(field)
    return pb.StepInput(name=name, type=kind, source=pb.Source(**{field: binding}))


def _resources(step, limits):
    location = step.location.child("resources")
    obj = Object(step.require("resources"), location, pb.Resources)
    fields = {
        "cpu_millis": obj.integer("cpu_millis"),
        "memory_mib": obj.integer("memory_mib"),
        "gpu": obj.integer("gpu", default=0, minimum=0),
    }
    for key, value in fields.items():
        if value > getattr(limits, key):
            raise location.child(key).error("resource_limit")
    return pb.Resources(**fields)


def _retry(step):
    obj = Object(step.value.get("retry", {}), step.location.child("retry"), pb.Retry)
    return pb.Retry(
        max_attempts=obj.integer("max_attempts", default=1),
        retry_on_command_error=obj.flag("retry_on_command_error"),
    )


def _timeouts(step):
    obj = Object(step.require("timeouts"), step.location.child("timeouts"), pb.Timeouts)
    return pb.Timeouts(
        startup_seconds=obj.integer("startup_seconds"),
        execution_seconds=obj.integer("execution_seconds"),
    )


def _step(value, location, limits):
    obj = Object(value, location, pb.Step)
    return pb.Step(
        id=obj.text("id"),
        image=obj.text("image"),
        command=obj.items(
            "command", lambda item, path: _text(item, path, nonempty=path.path.endswith("/0")),
            required=True,
        ),
        inputs=obj.items("inputs", _input),
        outputs=obj.items("outputs", _port),
        resources=_resources(obj, limits),
        retry=_retry(obj),
        timeouts=_timeouts(obj),
        cache=obj.flag("cache"),
    )


def _decode(value, limits):
    obj = Object(value, Location(), pb.Pipeline)
    schema = obj.text("schema")
    if schema != SCHEMA:
        raise obj.location.child("schema").error("unsupported_schema")
    return pb.Pipeline(
        schema=schema,
        parameters=obj.items("parameters", _parameter),
        external_inputs=obj.items("external_inputs", _port),
        steps=obj.items("steps", lambda item, path: _step(item, path, limits), required=True),
    )


def _index(items, collection, location):
    index = {}
    for position, item in enumerate(items):
        if item.name in index:
            path = location.child(collection).child(position).child("name")
            if location.step_id is not None:
                path = replace(path, port=item.name)
            raise path.error("duplicate_name")
        index[item.name] = item.type
    return index


def _step_location(step, position):
    return Location(f"/steps/{position}", step_id=step.id)


def _input_location(pipeline, step_index, input_index):
    step = pipeline.steps[step_index]
    return Location(
        f"/steps/{step_index}/inputs/{input_index}",
        step_id=step.id,
        port=step.inputs[input_index].name,
    )


def _validate_graph(pipeline):
    parameters = _index(pipeline.parameters, "parameters", Location())
    external = _index(pipeline.external_inputs, "external_inputs", Location())
    steps, outputs = {}, []
    for position, step in enumerate(pipeline.steps):
        location = _step_location(step, position)
        if step.id in steps:
            raise location.child("id").error("duplicate_name")
        steps[step.id] = position
        names = _index(step.inputs, "inputs", location)
        indexed_outputs = {}
        for index, port in enumerate(step.outputs):
            if port.name in names or port.name in indexed_outputs:
                path = replace(location.child("outputs").child(index), port=port.name)
                raise path.child("name").error("duplicate_name")
            indexed_outputs[port.name] = port.type
        outputs.append(indexed_outputs)

    edges = [[] for _ in pipeline.steps]
    for position, step in enumerate(pipeline.steps):
        for index, port in enumerate(step.inputs):
            location = _input_location(pipeline, position, index)
            binding = port.source.WhichOneof("binding")
            path = location.child("source").child(binding)
            if binding == "step_output":
                output = port.source.step_output
                if output.step_id not in steps:
                    raise path.child("step_id").error("unknown_source")
                producer = steps[output.step_id]
                source_type = outputs[producer].get(output.port)
                if source_type is None:
                    raise path.child("port").error("unknown_source")
                edges[position].append((producer, index))
            else:
                declarations = parameters if binding == "parameter" else external
                source_type = declarations.get(getattr(port.source, binding))
                if source_type is None:
                    raise path.error("unknown_source")
            if source_type != port.type:
                raise location.child("type").error("type_mismatch")

    _check_cycles(pipeline, edges)


def _check_cycles(pipeline, edges):
    active, completed = set(), set()
    for first in range(len(edges)):
        if first in completed:
            continue
        active.add(first)
        stack = [(first, iter(edges[first]))]
        while stack:
            step, inputs = stack[-1]
            edge = next(inputs, None)
            if edge is None:
                active.remove(step)
                completed.add(step)
                stack.pop()
                continue
            producer, input_index = edge
            if producer in active:
                path = _input_location(pipeline, step, input_index)
                raise path.child("source").child("step_output").error("cycle")
            if producer not in completed:
                active.add(producer)
                stack.append((producer, iter(edges[producer])))


def _normalize(pipeline):
    value = MessageToDict(
        pipeline, preserving_proto_field_name=True, always_print_fields_with_no_presence=True
    )

    def normalize_ports(ports):
        ports.sort(key=lambda port: port["name"].encode("utf-8"))
        for port in ports:
            kind = port["type"]
            kind["kind"] = kind["kind"].removeprefix("TYPE_KIND_").lower()

    normalize_ports(value["parameters"])
    normalize_ports(value["external_inputs"])
    for parameter in value["parameters"]:
        field = DEFAULT_FIELDS[parameter["type"]["kind"]]
        if field in parameter:
            parameter["default"] = parameter.pop(field)
    value["steps"].sort(key=lambda step: step["id"].encode("utf-8"))
    for step in value["steps"]:
        normalize_ports(step["inputs"])
        normalize_ports(step["outputs"])
    return value


def canonicalize(source: bytes, limits: Limits) -> CanonicalPipeline:
    """Возвращает канонические байты и SHA-256 только для проверенного IR."""
    pipeline = _decode(_read(source), limits)
    _validate_graph(pipeline)
    content = rfc8785.dumps(_normalize(pipeline))
    return CanonicalPipeline(pipeline.schema, content, sha256(content).hexdigest())
