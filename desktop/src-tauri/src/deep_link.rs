/// Parsed OAuth callback parameters.
#[derive(Debug, PartialEq)]
pub struct OAuthCallback {
    pub code: String,
    pub state: String,
}

/// Extract OAuth callback parameters from a list of deep link URLs.
/// Returns parsed callbacks for any URLs matching the uniclaw://oauth/callback pattern.
pub fn parse_oauth_callbacks(urls: &[url::Url]) -> Vec<OAuthCallback> {
    let mut callbacks = Vec::new();
    for url in urls {
        if url.scheme() != "uniclaw" {
            continue;
        }
        if url.host_str() == Some("oauth") || url.path().starts_with("/oauth/callback") {
            let params: std::collections::HashMap<String, String> =
                url.query_pairs().into_owned().collect();
            callbacks.push(OAuthCallback {
                code: params.get("code").cloned().unwrap_or_default(),
                state: params.get("state").cloned().unwrap_or_default(),
            });
        }
    }
    callbacks
}

#[cfg(test)]
mod tests {
    use super::*;

    fn parse(s: &str) -> url::Url {
        url::Url::parse(s).unwrap()
    }

    #[test]
    fn parses_valid_oauth_callback() {
        let urls = vec![parse("uniclaw://oauth/callback?code=abc123&state=xyz789")];
        let cbs = parse_oauth_callbacks(&urls);
        assert_eq!(cbs.len(), 1);
        assert_eq!(cbs[0].code, "abc123");
        assert_eq!(cbs[0].state, "xyz789");
    }

    #[test]
    fn parses_oauth_host_format() {
        let urls = vec![parse("uniclaw://oauth?code=c1&state=s1")];
        let cbs = parse_oauth_callbacks(&urls);
        assert_eq!(cbs.len(), 1);
        assert_eq!(cbs[0].code, "c1");
    }

    #[test]
    fn ignores_non_uniclaw_scheme() {
        let urls = vec![parse("https://oauth/callback?code=abc&state=xyz")];
        let cbs = parse_oauth_callbacks(&urls);
        assert!(cbs.is_empty());
    }

    #[test]
    fn ignores_non_oauth_path() {
        let urls = vec![parse("uniclaw://settings?key=value")];
        let cbs = parse_oauth_callbacks(&urls);
        assert!(cbs.is_empty());
    }

    #[test]
    fn handles_missing_params() {
        let urls = vec![parse("uniclaw://oauth/callback")];
        let cbs = parse_oauth_callbacks(&urls);
        assert_eq!(cbs.len(), 1);
        assert_eq!(cbs[0].code, "");
        assert_eq!(cbs[0].state, "");
    }

    #[test]
    fn handles_multiple_urls() {
        let urls = vec![
            parse("uniclaw://oauth/callback?code=a&state=1"),
            parse("https://example.com"),
            parse("uniclaw://oauth/callback?code=b&state=2"),
        ];
        let cbs = parse_oauth_callbacks(&urls);
        assert_eq!(cbs.len(), 2);
        assert_eq!(cbs[0].code, "a");
        assert_eq!(cbs[1].code, "b");
    }

    #[test]
    fn handles_empty_url_list() {
        let cbs = parse_oauth_callbacks(&[]);
        assert!(cbs.is_empty());
    }

    #[test]
    fn handles_url_encoded_params() {
        let urls = vec![parse(
            "uniclaw://oauth/callback?code=abc%20def&state=x%26y",
        )];
        let cbs = parse_oauth_callbacks(&urls);
        assert_eq!(cbs[0].code, "abc def");
        assert_eq!(cbs[0].state, "x&y");
    }

    #[test]
    fn partial_params_code_only() {
        let urls = vec![parse("uniclaw://oauth/callback?code=abc")];
        let cbs = parse_oauth_callbacks(&urls);
        assert_eq!(cbs.len(), 1);
        assert_eq!(cbs[0].code, "abc");
        assert_eq!(cbs[0].state, "");
    }

    #[test]
    fn partial_params_state_only() {
        let urls = vec![parse("uniclaw://oauth/callback?state=xyz")];
        let cbs = parse_oauth_callbacks(&urls);
        assert_eq!(cbs.len(), 1);
        assert_eq!(cbs[0].code, "");
        assert_eq!(cbs[0].state, "xyz");
    }

    #[test]
    fn duplicate_params_last_wins() {
        let urls = vec![parse(
            "uniclaw://oauth/callback?code=first&code=second&state=s",
        )];
        let cbs = parse_oauth_callbacks(&urls);
        assert_eq!(cbs.len(), 1);
        // HashMap::collect takes the last value for duplicate keys
        assert_eq!(cbs[0].code, "second");
    }

    #[test]
    fn fragment_ignored() {
        let urls = vec![parse(
            "uniclaw://oauth/callback?code=abc&state=xyz#fragment",
        )];
        let cbs = parse_oauth_callbacks(&urls);
        assert_eq!(cbs[0].code, "abc");
        assert_eq!(cbs[0].state, "xyz");
    }
}
