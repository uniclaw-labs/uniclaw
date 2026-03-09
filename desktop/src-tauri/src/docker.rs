use serde::Serialize;

#[derive(Debug, Serialize, Clone, PartialEq)]
pub struct ServiceStatus {
    pub name: String,
    pub status: String,
    pub health: String,
}

#[derive(Debug, Serialize)]
pub struct DockerStatus {
    pub services: Vec<ServiceStatus>,
    pub compose_available: bool,
}

#[derive(Debug, Serialize)]
pub struct DockerInfo {
    pub docker_running: bool,
    pub compose_available: bool,
    pub compose_version: String,
}

// ── Pure helper functions (testable without Tauri) ──────────────

/// Parse `docker compose ps --format json` NDJSON output into ServiceStatus entries.
pub fn parse_compose_ps_json(stdout: &str) -> Vec<ServiceStatus> {
    let mut services = Vec::new();
    for line in stdout.lines() {
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        if let Ok(val) = serde_json::from_str::<serde_json::Value>(line) {
            services.push(ServiceStatus {
                name: val["Name"].as_str().unwrap_or("unknown").to_string(),
                status: val["State"].as_str().unwrap_or("unknown").to_string(),
                health: val["Health"].as_str().unwrap_or("").to_string(),
            });
        }
    }
    services
}

/// Build the argument vector for `docker compose up`.
pub fn build_start_args(services: Option<&[String]>, build: bool) -> Vec<String> {
    let mut args = vec!["up".to_string(), "-d".to_string()];
    if build {
        args.push("--build".to_string());
    }
    if let Some(svcs) = services {
        args.extend(svcs.iter().cloned());
    }
    args
}

/// Build the argument vector for `docker compose logs`.
pub fn build_logs_args(service: Option<&str>, lines: Option<u32>) -> Vec<String> {
    let tail = lines.unwrap_or(200).to_string();
    let mut args = vec![
        "logs".to_string(),
        "--tail".to_string(),
        tail,
        "--no-color".to_string(),
    ];
    if let Some(svc) = service {
        args.push(svc.to_string());
    }
    args
}

/// Parse `docker compose version --short` output.
pub fn parse_compose_version(stdout: &[u8], success: bool) -> (bool, String) {
    if success {
        let ver = String::from_utf8_lossy(stdout).trim().to_string();
        (true, ver)
    } else {
        (false, String::new())
    }
}

/// Build a DockerInfo struct from raw command results.
pub fn build_docker_info(
    docker_running: bool,
    compose_result: Option<(bool, &[u8])>,
) -> DockerInfo {
    let (compose_available, compose_version) = match compose_result {
        Some((success, stdout)) => parse_compose_version(stdout, success),
        None => (false, String::new()),
    };
    DockerInfo {
        docker_running,
        compose_available,
        compose_version,
    }
}

/// Build a DockerStatus from command output.
pub fn build_docker_status_from_output(success: bool, stdout: &str) -> DockerStatus {
    if !success {
        return DockerStatus {
            services: vec![],
            compose_available: true,
        };
    }
    DockerStatus {
        services: parse_compose_ps_json(stdout),
        compose_available: true,
    }
}

/// Check the result of a `docker compose` command and return an error if it failed.
pub fn check_compose_result(success: bool, stderr: &str, action: &str) -> Result<(), String> {
    if !success {
        return Err(format!("docker compose {action} failed: {stderr}"));
    }
    Ok(())
}

/// Combine stdout and stderr from a `docker compose` command.
pub fn combine_compose_output(stdout: &str, stderr: &str) -> String {
    format!("{stdout}{stderr}")
}

#[cfg(test)]
mod tests {
    use super::*;

    // ── parse_compose_ps_json ───────────────────────────────────

    #[test]
    fn parse_single_service() {
        let stdout = r#"{"Name":"vehicle-api","State":"running","Health":"healthy"}"#;
        let svcs = parse_compose_ps_json(stdout);
        assert_eq!(svcs.len(), 1);
        assert_eq!(
            svcs[0],
            ServiceStatus {
                name: "vehicle-api".into(),
                status: "running".into(),
                health: "healthy".into(),
            }
        );
    }

    #[test]
    fn parse_multiple_services() {
        let stdout = r#"{"Name":"vehicle-api","State":"running","Health":"healthy"}
{"Name":"zeroclaw","State":"running","Health":""}"#;
        let svcs = parse_compose_ps_json(stdout);
        assert_eq!(svcs.len(), 2);
        assert_eq!(svcs[0].name, "vehicle-api");
        assert_eq!(svcs[1].name, "zeroclaw");
        assert_eq!(svcs[1].health, "");
    }

    #[test]
    fn parse_empty_output() {
        assert!(parse_compose_ps_json("").is_empty());
    }

    #[test]
    fn parse_blank_lines_between_json() {
        let stdout = r#"{"Name":"a","State":"running","Health":""}

{"Name":"b","State":"exited","Health":""}"#;
        let svcs = parse_compose_ps_json(stdout);
        assert_eq!(svcs.len(), 2);
    }

    #[test]
    fn parse_invalid_json_skipped() {
        let stdout = "not json\n{\"Name\":\"ok\",\"State\":\"running\",\"Health\":\"\"}";
        let svcs = parse_compose_ps_json(stdout);
        assert_eq!(svcs.len(), 1);
        assert_eq!(svcs[0].name, "ok");
    }

    #[test]
    fn parse_missing_fields_defaults() {
        let stdout = r#"{"Other":"value"}"#;
        let svcs = parse_compose_ps_json(stdout);
        assert_eq!(svcs.len(), 1);
        assert_eq!(svcs[0].name, "unknown");
        assert_eq!(svcs[0].status, "unknown");
        assert_eq!(svcs[0].health, "");
    }

    // ── build_start_args ────────────────────────────────────────

    #[test]
    fn start_args_default() {
        let args = build_start_args(None, false);
        assert_eq!(args, vec!["up", "-d"]);
    }

    #[test]
    fn start_args_with_build() {
        let args = build_start_args(None, true);
        assert_eq!(args, vec!["up", "-d", "--build"]);
    }

    #[test]
    fn start_args_with_services() {
        let svcs = vec!["vehicle-service".to_string(), "zeroclaw".to_string()];
        let args = build_start_args(Some(&svcs), false);
        assert_eq!(args, vec!["up", "-d", "vehicle-service", "zeroclaw"]);
    }

    #[test]
    fn start_args_with_build_and_services() {
        let svcs = vec!["vehicle-service".to_string()];
        let args = build_start_args(Some(&svcs), true);
        assert_eq!(args, vec!["up", "-d", "--build", "vehicle-service"]);
    }

    // ── build_logs_args ─────────────────────────────────────────

    #[test]
    fn logs_args_default() {
        let args = build_logs_args(None, None);
        assert_eq!(args, vec!["logs", "--tail", "200", "--no-color"]);
    }

    #[test]
    fn logs_args_custom_lines() {
        let args = build_logs_args(None, Some(50));
        assert_eq!(args, vec!["logs", "--tail", "50", "--no-color"]);
    }

    #[test]
    fn logs_args_with_service() {
        let args = build_logs_args(Some("zeroclaw"), None);
        assert_eq!(args, vec!["logs", "--tail", "200", "--no-color", "zeroclaw"]);
    }

    #[test]
    fn logs_args_with_service_and_lines() {
        let args = build_logs_args(Some("vehicle-api"), Some(100));
        assert_eq!(
            args,
            vec!["logs", "--tail", "100", "--no-color", "vehicle-api"]
        );
    }

    // ── parse_compose_version ───────────────────────────────────

    #[test]
    fn version_success() {
        let (available, ver) = parse_compose_version(b"2.24.6\n", true);
        assert!(available);
        assert_eq!(ver, "2.24.6");
    }

    #[test]
    fn version_failure() {
        let (available, ver) = parse_compose_version(b"", false);
        assert!(!available);
        assert_eq!(ver, "");
    }

    #[test]
    fn version_trims_whitespace() {
        let (available, ver) = parse_compose_version(b"  2.30.0  \n", true);
        assert!(available);
        assert_eq!(ver, "2.30.0");
    }

    // ── build_docker_info ───────────────────────────────────────

    #[test]
    fn docker_info_both_ok() {
        let info = build_docker_info(true, Some((true, b"2.29.0\n")));
        assert!(info.docker_running);
        assert!(info.compose_available);
        assert_eq!(info.compose_version, "2.29.0");
    }

    #[test]
    fn docker_info_docker_not_running() {
        let info = build_docker_info(false, Some((true, b"2.29.0\n")));
        assert!(!info.docker_running);
        assert!(info.compose_available);
    }

    #[test]
    fn docker_info_compose_missing() {
        let info = build_docker_info(true, None);
        assert!(info.docker_running);
        assert!(!info.compose_available);
        assert_eq!(info.compose_version, "");
    }

    #[test]
    fn docker_info_compose_failed() {
        let info = build_docker_info(true, Some((false, b"")));
        assert!(info.docker_running);
        assert!(!info.compose_available);
    }

    #[test]
    fn docker_info_both_down() {
        let info = build_docker_info(false, None);
        assert!(!info.docker_running);
        assert!(!info.compose_available);
    }

    // ── build_docker_status_from_output ─────────────────────────

    #[test]
    fn docker_status_success_with_services() {
        let stdout = r#"{"Name":"api","State":"running","Health":"healthy"}"#;
        let status = build_docker_status_from_output(true, stdout);
        assert_eq!(status.services.len(), 1);
        assert_eq!(status.services[0].name, "api");
        assert!(status.compose_available);
    }

    #[test]
    fn docker_status_failure_returns_empty() {
        let status = build_docker_status_from_output(false, "error output");
        assert!(status.services.is_empty());
        assert!(status.compose_available);
    }

    #[test]
    fn docker_status_success_empty_output() {
        let status = build_docker_status_from_output(true, "");
        assert!(status.services.is_empty());
    }

    // ── check_compose_result ────────────────────────────────────

    #[test]
    fn compose_result_success() {
        assert!(check_compose_result(true, "", "up").is_ok());
    }

    #[test]
    fn compose_result_failure() {
        let err = check_compose_result(false, "network error", "down").unwrap_err();
        assert!(err.contains("docker compose down failed"));
        assert!(err.contains("network error"));
    }

    #[test]
    fn compose_result_restart_failure() {
        let err = check_compose_result(false, "no such service", "restart").unwrap_err();
        assert!(err.contains("docker compose restart failed"));
    }

    // ── combine_compose_output ──────────────────────────────────

    #[test]
    fn combine_output_both_present() {
        let out = combine_compose_output("stdout data\n", "stderr data\n");
        assert_eq!(out, "stdout data\nstderr data\n");
    }

    #[test]
    fn combine_output_empty_stderr() {
        let out = combine_compose_output("stdout only\n", "");
        assert_eq!(out, "stdout only\n");
    }

    #[test]
    fn combine_output_both_empty() {
        let out = combine_compose_output("", "");
        assert_eq!(out, "");
    }
}
