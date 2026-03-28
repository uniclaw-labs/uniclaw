use serde::Serialize;

/// Validate a Docker Compose service or profile name.
///
/// Only allows alphanumeric characters, hyphens, and underscores (must start
/// with an alphanumeric character) to prevent command injection via compose args.
pub fn is_valid_compose_name(name: &str) -> bool {
    if name.is_empty() || name.len() > 128 {
        return false;
    }
    let mut chars = name.chars();
    match chars.next() {
        Some(c) if c.is_ascii_alphanumeric() => {}
        _ => return false,
    }
    chars.all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}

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
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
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
///
/// Profile flags (e.g. `--profile command`) are placed before the `up` subcommand
/// as required by `docker compose`.
pub fn build_start_args(
    services: Option<&[String]>,
    build: bool,
    profiles: Option<&[String]>,
) -> Result<Vec<String>, String> {
    let mut args = Vec::new();
    if let Some(profs) = profiles {
        for p in profs {
            if !is_valid_compose_name(p) {
                return Err(format!("Invalid profile name: {p}"));
            }
            args.push("--profile".to_string());
            args.push(p.clone());
        }
    }
    args.push("up".to_string());
    args.push("-d".to_string());
    args.push("--force-recreate".to_string());
    if build {
        args.push("--build".to_string());
    }
    if let Some(svcs) = services {
        for s in svcs {
            if !is_valid_compose_name(s) {
                return Err(format!("Invalid service name: {s}"));
            }
        }
        args.extend(svcs.iter().cloned());
    }
    Ok(args)
}

/// Determine which Docker Compose profiles to activate based on AI_MODE.
pub fn profiles_for_ai_mode(ai_mode: &str) -> Vec<String> {
    match ai_mode {
        "command" => vec!["command".to_string()],
        "gemma" => vec!["gemma".to_string()],
        _ => vec![],
    }
}

/// Read AI_MODE from a .env file's contents.
pub fn read_ai_mode(env_content: &str) -> String {
    for line in env_content.lines() {
        let trimmed = line.trim();
        if let Some(value) = trimmed.strip_prefix("AI_MODE=") {
            let val = value.trim();
            if !val.is_empty() {
                return val.to_string();
            }
        }
    }
    "anthropic".to_string()
}

/// Build the argument vector for `docker compose logs`.
pub fn build_logs_args(service: Option<&str>, lines: Option<u32>) -> Result<Vec<String>, String> {
    let tail = lines.unwrap_or(200).to_string();
    let mut args = vec![
        "logs".to_string(),
        "--tail".to_string(),
        tail,
        "--no-color".to_string(),
    ];
    if let Some(svc) = service {
        if !is_valid_compose_name(svc) {
            return Err(format!("Invalid service name: {svc}"));
        }
        args.push(svc.to_string());
    }
    Ok(args)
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
pub fn build_docker_status_from_output(success: bool, stdout: &str, stderr: &str) -> DockerStatus {
    if !success {
        let err_msg = if stderr.trim().is_empty() {
            "docker compose ps failed".to_string()
        } else {
            stderr.trim().to_string()
        };
        return DockerStatus {
            services: vec![],
            compose_available: true,
            error: Some(err_msg),
        };
    }
    DockerStatus {
        services: parse_compose_ps_json(stdout),
        compose_available: true,
        error: None,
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
        let args = build_start_args(None, false, None);
        assert_eq!(
            args,
            Ok(vec![
                "up".to_string(),
                "-d".to_string(),
                "--force-recreate".to_string()
            ])
        );
    }

    #[test]
    fn start_args_with_build() {
        let args = build_start_args(None, true, None);
        assert_eq!(
            args,
            Ok(vec![
                "up".to_string(),
                "-d".to_string(),
                "--force-recreate".to_string(),
                "--build".to_string()
            ])
        );
    }

    #[test]
    fn start_args_with_services() {
        let svcs = vec!["vehicle-service".to_string(), "zeroclaw".to_string()];
        let args = build_start_args(Some(&svcs), false, None);
        assert_eq!(
            args,
            Ok(vec![
                "up".to_string(),
                "-d".to_string(),
                "--force-recreate".to_string(),
                "vehicle-service".to_string(),
                "zeroclaw".to_string()
            ])
        );
    }

    #[test]
    fn start_args_with_build_and_services() {
        let svcs = vec!["vehicle-service".to_string()];
        let args = build_start_args(Some(&svcs), true, None);
        assert_eq!(
            args,
            Ok(vec![
                "up".to_string(),
                "-d".to_string(),
                "--force-recreate".to_string(),
                "--build".to_string(),
                "vehicle-service".to_string()
            ])
        );
    }

    #[test]
    fn start_args_with_command_profile() {
        let profiles = vec!["command".to_string()];
        let args = build_start_args(None, false, Some(&profiles));
        assert_eq!(
            args,
            Ok(vec![
                "--profile".to_string(),
                "command".to_string(),
                "up".to_string(),
                "-d".to_string(),
                "--force-recreate".to_string()
            ])
        );
    }

    #[test]
    fn start_args_with_gemma_profile_and_build() {
        let profiles = vec!["gemma".to_string()];
        let args = build_start_args(None, true, Some(&profiles));
        assert_eq!(
            args,
            Ok(vec![
                "--profile".to_string(),
                "gemma".to_string(),
                "up".to_string(),
                "-d".to_string(),
                "--force-recreate".to_string(),
                "--build".to_string()
            ])
        );
    }

    #[test]
    fn start_args_with_multiple_profiles() {
        let profiles = vec!["command".to_string(), "test".to_string()];
        let args = build_start_args(None, false, Some(&profiles));
        assert_eq!(
            args,
            Ok(vec![
                "--profile".to_string(),
                "command".to_string(),
                "--profile".to_string(),
                "test".to_string(),
                "up".to_string(),
                "-d".to_string(),
                "--force-recreate".to_string()
            ])
        );
    }

    #[test]
    fn start_args_empty_profiles() {
        let profiles: Vec<String> = vec![];
        let args = build_start_args(None, false, Some(&profiles));
        assert_eq!(
            args,
            Ok(vec![
                "up".to_string(),
                "-d".to_string(),
                "--force-recreate".to_string()
            ])
        );
    }

    // ── profiles_for_ai_mode ─────────────────────────────────────

    #[test]
    fn profiles_for_anthropic() {
        assert!(profiles_for_ai_mode("anthropic").is_empty());
    }

    #[test]
    fn profiles_for_command() {
        assert_eq!(profiles_for_ai_mode("command"), vec!["command"]);
    }

    #[test]
    fn profiles_for_gemma() {
        assert_eq!(profiles_for_ai_mode("gemma"), vec!["gemma"]);
    }

    #[test]
    fn profiles_for_openai() {
        assert!(profiles_for_ai_mode("openai").is_empty());
    }

    #[test]
    fn profiles_for_google() {
        assert!(profiles_for_ai_mode("google").is_empty());
    }

    #[test]
    fn profiles_for_unknown() {
        assert!(profiles_for_ai_mode("unknown").is_empty());
    }

    // ── read_ai_mode ─────────────────────────────────────────────

    #[test]
    fn read_ai_mode_anthropic() {
        let env = "VEHICLE_API_TOKEN=abc\nAI_MODE=anthropic\n";
        assert_eq!(read_ai_mode(env), "anthropic");
    }

    #[test]
    fn read_ai_mode_command() {
        let env = "AI_MODE=command\nOTHER=val\n";
        assert_eq!(read_ai_mode(env), "command");
    }

    #[test]
    fn read_ai_mode_gemma() {
        let env = "AI_MODE=gemma\n";
        assert_eq!(read_ai_mode(env), "gemma");
    }

    #[test]
    fn read_ai_mode_openai() {
        let env = "AI_MODE=openai\n";
        assert_eq!(read_ai_mode(env), "openai");
    }

    #[test]
    fn read_ai_mode_google() {
        let env = "AI_MODE=google\n";
        assert_eq!(read_ai_mode(env), "google");
    }

    #[test]
    fn read_ai_mode_missing_defaults_anthropic() {
        let env = "VEHICLE_API_TOKEN=abc\n";
        assert_eq!(read_ai_mode(env), "anthropic");
    }

    #[test]
    fn read_ai_mode_empty_value_defaults() {
        let env = "AI_MODE=\n";
        assert_eq!(read_ai_mode(env), "anthropic");
    }

    // ── build_logs_args ─────────────────────────────────────────

    #[test]
    fn logs_args_default() {
        let args = build_logs_args(None, None);
        assert_eq!(
            args,
            Ok(vec![
                "logs".to_string(),
                "--tail".to_string(),
                "200".to_string(),
                "--no-color".to_string()
            ])
        );
    }

    #[test]
    fn logs_args_custom_lines() {
        let args = build_logs_args(None, Some(50));
        assert_eq!(
            args,
            Ok(vec![
                "logs".to_string(),
                "--tail".to_string(),
                "50".to_string(),
                "--no-color".to_string()
            ])
        );
    }

    #[test]
    fn logs_args_with_service() {
        let args = build_logs_args(Some("zeroclaw"), None);
        assert_eq!(
            args,
            Ok(vec![
                "logs".to_string(),
                "--tail".to_string(),
                "200".to_string(),
                "--no-color".to_string(),
                "zeroclaw".to_string()
            ])
        );
    }

    #[test]
    fn logs_args_with_service_and_lines() {
        let args = build_logs_args(Some("vehicle-api"), Some(100));
        assert_eq!(
            args,
            Ok(vec![
                "logs".to_string(),
                "--tail".to_string(),
                "100".to_string(),
                "--no-color".to_string(),
                "vehicle-api".to_string()
            ])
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
        let status = build_docker_status_from_output(true, stdout, "");
        assert_eq!(status.services.len(), 1);
        assert_eq!(status.services[0].name, "api");
        assert!(status.compose_available);
        assert!(status.error.is_none());
    }

    #[test]
    fn docker_status_failure_returns_empty_with_error() {
        let status = build_docker_status_from_output(false, "", "no config found");
        assert!(status.services.is_empty());
        assert!(status.compose_available);
        assert_eq!(status.error.as_deref(), Some("no config found"));
    }

    #[test]
    fn docker_status_failure_empty_stderr_gives_default_error() {
        let status = build_docker_status_from_output(false, "", "");
        assert!(status.services.is_empty());
        assert_eq!(status.error.as_deref(), Some("docker compose ps failed"));
    }

    #[test]
    fn docker_status_success_empty_output() {
        let status = build_docker_status_from_output(true, "", "");
        assert!(status.services.is_empty());
        assert!(status.error.is_none());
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
