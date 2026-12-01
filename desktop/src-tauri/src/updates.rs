//! Update channels and the small decisions around them (no network, no window: unit-tested).
//!
//! * **stable** — `latest.json` on the newest GitHub Release (`/releases/latest/download/latest.json`), published
//!   by the release workflow for every `vX.Y.Z` tag.
//! * **beta** — `beta.json` on the rolling `updater-beta` release, refreshed by every build of `main`
//!   (versions like `0.2.1-beta.57`). People who turn on *Beta updates* get whichever of the two is newer, so a
//!   stable release that overtakes the last beta still reaches them.
//!
//! Every update is verified against the updater public key compiled into the app (`plugins.updater.pubkey`), so
//! the manifest host can only offer builds signed with the owner's private key.

use semver::Version;

/// GitHub repository that publishes releases (set by the release workflow; the public app repository by default).
pub const DEFAULT_REPO: &str = "Kentucky-ai/opentakeoff";
/// The rolling release that holds `beta.json`.
pub const BETA_RELEASE_TAG: &str = "updater-beta";
/// How often a running app looks for updates (it also looks shortly after start).
pub const CHECK_EVERY: std::time::Duration = std::time::Duration::from_secs(6 * 60 * 60);
/// The placeholder in `tauri.conf.json` until the owner generates the updater key pair.
pub const PUBKEY_PLACEHOLDER: &str = "REPLACE_WITH_UPDATER_PUBLIC_KEY";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Channel {
    Stable,
    Beta,
}

impl Channel {
    /// The channel's name in the platform's update URL.
    pub fn slug(self) -> &'static str {
        match self {
            Channel::Stable => "stable",
            Channel::Beta => "beta",
        }
    }

    pub fn manifest_name(self) -> &'static str {
        match self {
            Channel::Stable => "latest.json",
            Channel::Beta => "beta.json",
        }
    }
}

/// Where a channel's manifest lives. `base` (from `OTP_UPDATE_BASE_URL`) replaces GitHub for local tests; the
/// signature check still applies.
pub fn manifest_url(channel: Channel, repo: &str, base: Option<&str>) -> String {
    if let Some(base) = base.map(|b| b.trim_end_matches('/')).filter(|b| !b.is_empty()) {
        return format!("{base}/{}", channel.manifest_name());
    }
    match channel {
        Channel::Stable => format!("https://github.com/{repo}/releases/latest/download/latest.json"),
        Channel::Beta => format!("https://github.com/{repo}/releases/download/{BETA_RELEASE_TAG}/beta.json"),
    }
}

/// The Kentucky AI platform's update endpoint: the same Tauri manifest as GitHub's, served so the platform can count
/// anonymous active installs. `{{target}}`, `{{arch}}` and `{{current_version}}` are filled in by the updater.
pub const PLATFORM_UPDATES_URL: &str = "https://app.kentucky-ai.com/api/ka/v1/updates";
/// The one request header that carries the anonymous install ID (only to the platform, never to GitHub).
pub const INSTALL_HEADER: &str = "X-OT-Install";
/// The platform is asked at most this often (seconds); the rest of the time updates come from GitHub directly.
pub const PLATFORM_EVERY_S: u64 = 24 * 60 * 60;

/// Where the platform endpoint is: `OTP_UPDATE_PLATFORM_URL` (tests) wins; a test that points the updater at its own
/// server with `OTP_UPDATE_BASE_URL` alone never reaches the real platform; otherwise the real one.
pub fn platform_base(env_platform: Option<&str>, env_base: Option<&str>) -> Option<String> {
    let set = |v: Option<&str>| v.map(|v| v.trim().trim_end_matches('/')).filter(|v| !v.is_empty()).map(str::to_owned);
    match (set(env_platform), set(env_base)) {
        (Some(platform), _) => Some(platform),
        (None, Some(_)) => None,
        (None, None) => Some(PLATFORM_UPDATES_URL.to_string()),
    }
}

pub fn platform_url(platform_base: &str, channel: Channel) -> String {
    format!(
        "{}/{}.json?target={{{{target}}}}&arch={{{{arch}}}}&version={{{{current_version}}}}",
        platform_base.trim_end_matches('/'),
        channel.slug()
    )
}

/// Has a day passed since the platform was last asked? (A clock that went backwards counts as due.)
pub fn platform_due(last_checked: Option<u64>, now: u64) -> bool {
    match last_checked {
        Some(last) if now >= last => now - last >= PLATFORM_EVERY_S,
        _ => true,
    }
}

/// One place to ask for a channel's manifest. `install_id` is set only on the platform endpoint.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Endpoint {
    pub url: String,
    pub install_id: Option<String>,
    pub platform: bool,
}

/// The endpoints to try for a channel, in order: the platform first (with the install ID header) when the person
/// allows it, has an ID, the platform is due and there is one to ask; GitHub (or the test base) always, without
/// the header, so updates still work when the platform is down or the person opted out.
pub fn endpoints(
    channel: Channel,
    repo: &str,
    base: Option<&str>,
    platform: Option<&str>,
    install_id: Option<&str>,
    platform_is_due: bool,
) -> Vec<Endpoint> {
    let mut list = Vec::new();
    if let (Some(platform), Some(id), true) = (platform, install_id, platform_is_due) {
        list.push(Endpoint { url: platform_url(platform, channel), install_id: Some(id.to_string()), platform: true });
    }
    list.push(Endpoint { url: manifest_url(channel, repo, base), install_id: None, platform: false });
    list
}

/// The channels to check: stable always, beta too when the person opted in.
pub fn channels(beta_updates: bool) -> &'static [Channel] {
    if beta_updates { &[Channel::Stable, Channel::Beta] } else { &[Channel::Stable] }
}

/// Is the compiled-in updater key a real one? Until the owner pastes theirs, the app does not check at all.
pub fn pubkey_configured(pubkey: &str) -> bool {
    let key = pubkey.trim();
    !key.is_empty() && key != PUBKEY_PLACEHOLDER
}

/// Of the versions the channels offered (each already newer than the running app), the one to install.
pub fn newest<'a>(offers: impl IntoIterator<Item = &'a str>) -> Option<&'a str> {
    offers
        .into_iter()
        .filter_map(|v| Version::parse(v.trim_start_matches('v')).ok().map(|parsed| (parsed, v)))
        .max_by(|a, b| a.0.cmp(&b.0))
        .map(|(_, v)| v)
}

/// What to say when no update was found: "up to date" only if every channel answered.
pub fn no_update_message(current: &str, failed_channels: &[&str]) -> String {
    if failed_channels.is_empty() {
        format!("OpenTakeoff {current} is up to date.")
    } else {
        format!(
            "Could not check for updates ({} unreachable); OpenTakeoff {current} keeps running. It tries again in 6 hours.",
            failed_channels.join(", ")
        )
    }
}

/// The "Update available" banner the shell injects into the app page. Its button is a link to
/// [`APPLY_PATH`], which the window's navigation guard turns into "restart to update" (the page has no IPC).
pub const APPLY_PATH: &str = "/__otp_desktop/restart-to-update";

pub fn banner_js(version: &str) -> String {
    let version: String = version.chars().filter(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '+')).collect();
    format!(
        r#"(function(){{
  if (document.getElementById('otp-desktop-update')) return;
  var bar = document.createElement('div');
  bar.id = 'otp-desktop-update';
  bar.setAttribute('role', 'status');
  bar.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647;display:flex;gap:12px;align-items:center;'
    + 'padding:10px 14px;border-radius:10px;background:#15191c;color:#e8eced;font:14px/1.4 system-ui,-apple-system,Segoe UI,sans-serif;'
    + 'box-shadow:0 6px 24px rgba(0,0,0,.25)';
  var text = document.createElement('span');
  text.textContent = 'Update available — OpenTakeoff {version}';
  var go = document.createElement('a');
  go.href = '{APPLY_PATH}';
  go.textContent = 'Restart to update';
  go.style.cssText = 'color:#0c0e0f;background:#62d4dc;padding:6px 10px;border-radius:6px;text-decoration:none;font-weight:600';
  var later = document.createElement('button');
  later.type = 'button';
  later.textContent = 'Later';
  later.style.cssText = 'background:none;border:0;color:#9aa6ad;cursor:pointer;font:inherit';
  later.onclick = function(){{ bar.remove(); }};
  bar.append(text, go, later);
  (document.body || document.documentElement).appendChild(bar);
}})();"#
    )
}

/// Before installing: leave the current page inside the app (React unmounts the canvas, which flushes a pending
/// save), so the next navigation does not interrupt a save in flight.
pub const FLUSH_JS: &str = "try{history.pushState(null,'','/');window.dispatchEvent(new PopStateEvent('popstate'));}catch(e){}";

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn manifests_live_on_github_releases_or_a_test_server() {
        assert_eq!(
            manifest_url(Channel::Stable, "Kentucky-ai/opentakeoff", None),
            "https://github.com/Kentucky-ai/opentakeoff/releases/latest/download/latest.json"
        );
        assert_eq!(
            manifest_url(Channel::Beta, "Kentucky-ai/opentakeoff", None),
            "https://github.com/Kentucky-ai/opentakeoff/releases/download/updater-beta/beta.json"
        );
        assert_eq!(manifest_url(Channel::Beta, "x/y", Some("http://127.0.0.1:8900/")), "http://127.0.0.1:8900/beta.json");
        assert_eq!(manifest_url(Channel::Stable, "x/y", Some("")), "https://github.com/x/y/releases/latest/download/latest.json");
    }

    #[test]
    fn beta_adds_a_channel_and_the_newest_offer_wins() {
        assert_eq!(channels(false), &[Channel::Stable]);
        assert_eq!(channels(true), &[Channel::Stable, Channel::Beta]);
        assert_eq!(newest(["0.2.0", "0.2.1-beta.7"]), Some("0.2.1-beta.7"));
        // A stable release overtakes the last beta of its line.
        assert_eq!(newest(["0.3.0", "0.3.0-beta.12"]), Some("0.3.0"));
        assert_eq!(newest(["v0.2.0"]), Some("v0.2.0"));
        assert_eq!(newest(["not-a-version"]), None);
        assert_eq!(newest(Vec::<&str>::new()), None);
    }

    #[test]
    fn a_failed_check_is_not_reported_as_up_to_date() {
        assert_eq!(no_update_message("0.2.0", &[]), "OpenTakeoff 0.2.0 is up to date.");
        let m = no_update_message("0.2.0", &["beta.json"]);
        assert!(m.starts_with("Could not check for updates (beta.json unreachable)") && !m.contains("up to date"), "{m}");
    }

    #[test]
    fn placeholder_key_disables_updates() {
        assert!(!pubkey_configured(PUBKEY_PLACEHOLDER));
        assert!(!pubkey_configured("  "));
        assert!(pubkey_configured("dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWduIHB1YmxpYyBrZXk6"));
    }

    #[test]
    fn banner_links_to_the_apply_path_and_cannot_be_injected_into() {
        let js = banner_js("0.2.1-beta.3");
        assert!(js.contains(APPLY_PATH) && js.contains("OpenTakeoff 0.2.1-beta.3") && js.contains("Restart to update"));
        let hostile = banner_js("1.0.0'</script><script>alert(1)//");
        assert!(!hostile.contains('\'') || !hostile.contains("alert(1)//'"), "{hostile}");
        assert!(hostile.contains("OpenTakeoff 1.0.0scriptscriptalert1"));
    }

    #[test]
    fn the_install_id_goes_only_to_the_platform_and_only_when_allowed_and_due() {
        let repo = "x/y";
        let plat = Some("https://platform.test/api/ka/v1/updates");
        let urls = |id: Option<&str>, due: bool, base: Option<&str>, platform: Option<&str>| {
            endpoints(Channel::Stable, repo, base, platform, id, due)
        };
        // on, due: platform first with the header, GitHub second without
        let on = urls(Some("id-1"), true, None, plat);
        assert_eq!(on.len(), 2);
        assert!(on[0].platform && on[0].install_id.as_deref() == Some("id-1"));
        assert_eq!(
            on[0].url,
            "https://platform.test/api/ka/v1/updates/stable.json?target={{target}}&arch={{arch}}&version={{current_version}}"
        );
        assert!(!on[1].platform && on[1].install_id.is_none() && on[1].url.contains("github.com"), "fallback has no header");
        // off (no ID to send): GitHub only, nothing for the platform
        let off = urls(None, true, None, plat);
        assert_eq!(off.len(), 1);
        assert!(off[0].install_id.is_none() && !off[0].platform);
        // not due yet: GitHub only
        assert_eq!(urls(Some("id-1"), false, None, plat).len(), 1);
        // beta keeps its own manifest and slug
        let beta = endpoints(Channel::Beta, repo, None, plat, Some("id-1"), true);
        assert!(beta[0].url.contains("/beta.json?") && beta[1].url.ends_with("/updater-beta/beta.json"));
        // a test base without a platform override never reaches the real platform
        assert_eq!(platform_base(None, Some("http://127.0.0.1:9")), None);
        assert_eq!(platform_base(Some("http://127.0.0.1:8/"), Some("http://127.0.0.1:9")).as_deref(), Some("http://127.0.0.1:8"));
        assert_eq!(platform_base(None, None).as_deref(), Some(PLATFORM_UPDATES_URL));
    }

    #[test]
    fn the_platform_is_asked_at_most_once_a_day() {
        assert!(platform_due(None, 1_000));
        assert!(!platform_due(Some(1_000), 1_000 + PLATFORM_EVERY_S - 1));
        assert!(platform_due(Some(1_000), 1_000 + PLATFORM_EVERY_S));
        assert!(platform_due(Some(5_000), 1_000), "a clock that went backwards asks again");
    }
}
