use std::{env, net::SocketAddr, process::ExitCode};

const USAGE: &str = "Использование: qbit <api|orchestrator|provisioner>";

enum Config {
    Api { bind: SocketAddr },
    Orchestrator,
    Provisioner,
}

impl Config {
    fn from_role(role: &str) -> Result<Self, &'static str> {
        match role {
            "api" => {
                let bind = match env::var("QBIT_API_BIND") {
                    Ok(value) => value.parse().map_err(|_| {
                        "QBIT_API_BIND должен содержать IP-адрес и порт (например, 127.0.0.1:8080)"
                    })?,
                    Err(env::VarError::NotPresent) => SocketAddr::from(([127, 0, 0, 1], 8080)),
                    Err(env::VarError::NotUnicode(_)) => {
                        return Err("QBIT_API_BIND должен содержать текст в UTF-8");
                    }
                };
                Ok(Self::Api { bind })
            }
            "orchestrator" => Ok(Self::Orchestrator),
            "provisioner" => Ok(Self::Provisioner),
            _ => Err("Укажите роль api, orchestrator или provisioner"),
        }
    }

    fn run(self) {
        match self {
            Self::Api { bind } => println!("Каркас api, настроенный адрес {bind}"),
            Self::Orchestrator => println!("Каркас orchestrator"),
            Self::Provisioner => println!("Каркас provisioner"),
        }
    }
}

fn main() -> ExitCode {
    let mut args = env::args_os().skip(1);
    let role = args.next();
    let role = role.as_deref().and_then(|value| value.to_str());

    if args.next().is_some() {
        eprintln!("{USAGE}");
        return ExitCode::from(2);
    }

    match role {
        Some("-h" | "--help") => {
            println!("{USAGE}");
            ExitCode::SUCCESS
        }
        Some(role) => match Config::from_role(role) {
            Ok(config) => {
                config.run();
                ExitCode::SUCCESS
            }
            Err(message) => {
                eprintln!("{message}");
                ExitCode::from(2)
            }
        },
        None => {
            eprintln!("{USAGE}");
            ExitCode::from(2)
        }
    }
}
