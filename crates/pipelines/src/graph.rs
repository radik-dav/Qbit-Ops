use std::collections::{HashMap, HashSet};

use crate::proto::{Pipeline, Port, Step, StepInput, source::Binding};
use crate::{Location, Result};

struct Edge {
    producer: usize,
    input: usize,
}

pub(crate) fn validate(pipeline: &Pipeline) -> Result<()> {
    let root = Location::default();
    let mut parameters = HashMap::new();
    for (index, parameter) in pipeline.parameters.iter().enumerate() {
        if parameters
            .insert(parameter.name.as_str(), &parameter.r#type)
            .is_some()
        {
            return Err(root
                .child("parameters")
                .index(index)
                .child("name")
                .error("duplicate_name"));
        }
    }

    let mut external_inputs = HashMap::new();
    for (index, port) in pipeline.external_inputs.iter().enumerate() {
        if external_inputs
            .insert(port.name.as_str(), &port.r#type)
            .is_some()
        {
            return Err(root
                .child("external_inputs")
                .index(index)
                .child("name")
                .error("duplicate_name"));
        }
    }

    let mut steps = HashMap::new();
    let outputs = pipeline
        .steps
        .iter()
        .enumerate()
        .map(|(index, step)| {
            let location = step_location(step, index);
            if steps.insert(step.id.as_str(), index).is_some() {
                return Err(location.child("id").error("duplicate_name"));
            }
            index_ports(step, &location)
        })
        .collect::<Result<Vec<_>>>()?;

    let mut edges: Vec<Vec<Edge>> = pipeline.steps.iter().map(|_| Vec::new()).collect();
    for (index, step) in pipeline.steps.iter().enumerate() {
        for (port_index, port) in step.inputs.iter().enumerate() {
            let location = input_location(step, index, port, port_index);
            let source = location.child("source");
            let binding = port
                .source
                .as_ref()
                .and_then(|source| source.binding.as_ref())
                .expect("validated source");
            let from_type = match binding {
                Binding::Parameter(name) => parameters
                    .get(name.as_str())
                    .copied()
                    .ok_or_else(|| source.child("parameter").error("unknown_source"))?,
                Binding::ExternalInput(name) => external_inputs
                    .get(name.as_str())
                    .copied()
                    .ok_or_else(|| source.child("external_input").error("unknown_source"))?,
                Binding::StepOutput(output) => {
                    let source = source.child("step_output");
                    let &producer = steps
                        .get(output.step_id.as_str())
                        .ok_or_else(|| source.child("step_id").error("unknown_source"))?;
                    let from = outputs[producer]
                        .get(output.port.as_str())
                        .ok_or_else(|| source.child("port").error("unknown_source"))?;
                    edges[index].push(Edge {
                        producer,
                        input: port_index,
                    });
                    &from.r#type
                }
            };
            if from_type != &port.r#type {
                return Err(location.child("type").error("type_mismatch"));
            }
        }
    }

    check_cycles(pipeline, &edges)
}

fn index_ports<'a>(step: &'a Step, location: &Location<'_>) -> Result<HashMap<&'a str, &'a Port>> {
    let mut names = HashSet::new();
    for (index, port) in step.inputs.iter().enumerate() {
        if !names.insert(port.name.as_str()) {
            return Err(duplicate_port(location, "inputs", index, &port.name));
        }
    }

    let mut outputs = HashMap::new();
    for (index, port) in step.outputs.iter().enumerate() {
        if !names.insert(port.name.as_str()) {
            return Err(duplicate_port(location, "outputs", index, &port.name));
        }
        outputs.insert(port.name.as_str(), port);
    }
    Ok(outputs)
}

fn duplicate_port(
    location: &Location<'_>,
    collection: &str,
    index: usize,
    name: &str,
) -> crate::ValidationError {
    Location {
        port: Some(name),
        ..location.child(collection).index(index).child("name")
    }
    .error("duplicate_name")
}

fn step_location(step: &Step, index: usize) -> Location<'_> {
    Location {
        step_id: Some(&step.id),
        ..Location::default().child("steps").index(index)
    }
}

fn input_location<'a>(
    step: &'a Step,
    index: usize,
    input: &'a StepInput,
    port_index: usize,
) -> Location<'a> {
    let location = step_location(step, index);
    Location {
        port: Some(&input.name),
        ..location.child("inputs").index(port_index)
    }
}

#[derive(Clone, Copy)]
enum Visit {
    New,
    Active,
    Done,
}

fn check_cycles(pipeline: &Pipeline, edges: &[Vec<Edge>]) -> Result<()> {
    let mut visits = vec![Visit::New; edges.len()];
    let mut stack = Vec::new();
    for root in 0..edges.len() {
        if !matches!(visits[root], Visit::New) {
            continue;
        }
        visits[root] = Visit::Active;
        stack.push((root, edges[root].iter()));
        while let Some((step, outgoing)) = stack.last_mut() {
            let Some(edge) = outgoing.next() else {
                visits[*step] = Visit::Done;
                stack.pop();
                continue;
            };
            match visits[edge.producer] {
                Visit::New => {
                    visits[edge.producer] = Visit::Active;
                    stack.push((edge.producer, edges[edge.producer].iter()));
                }
                Visit::Active => {
                    let node = &pipeline.steps[*step];
                    return Err(
                        input_location(node, *step, &node.inputs[edge.input], edge.input)
                            .child("source")
                            .child("step_output")
                            .error("cycle"),
                    );
                }
                Visit::Done => {}
            }
        }
    }
    Ok(())
}
