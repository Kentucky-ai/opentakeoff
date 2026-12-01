//! The Kentucky AI portal shown inside the app window (no window code here: unit-tested).
//!
//! The page (the app's Marketplace route) asks the shell to place a child webview over its content area by
//! navigating to `/__otp_desktop/portal?op=…`, the same cancelled-navigation channel the update banner uses (the page
//! has no IPC). The child webview shows the platform's own pages. This module decides what is allowed:
//!
//! * the portal origin (`KENTUCKY_AI_URL`, else the production platform) stays inside the pane;
//! * the app's own OAuth return (`http://127.0.0.1:<app port>/auth/callback`) is allowed, so signing in inside the
//!   pane signs the app in too (one login for both);
//! * payments happen on the portal's own billing page (`/ka/billing/`, Stripe's Payment Element), so that page, and only
//!   that page, may also load Stripe's hosts and the card issuer's 3-D Secure page (which Stripe loads in a frame of the
//!   page and which can be any https host): they stay inside the pane;
//! * everything else on http/https/mailto (docs, Google, Microsoft or other single-sign-on pages, which refuse embedded
//!   browsers, and any link off the portal) opens in the system browser;
//! * anything else (`file:`, `javascript:`, `data:`, …) is refused.

use url::Url;

/// The path the page navigates to for a command; the shell cancels the navigation and acts on the query.
pub const COMMAND_PATH: &str = "/__otp_desktop/portal";
/// The production platform; `KENTUCKY_AI_URL` overrides it (the same variable the server reads).
pub const DEFAULT_PLATFORM: &str = "https://app.kentucky-ai.com";
/// The app's OAuth return path on the loopback server.
pub const CALLBACK_PATH: &str = "/auth/callback";

/// The one-time sign-in link the pane opens with (used up once the pane has opened it).
pub const SIGN_IN_LINK_PATH: &str = "/user/app-sign-in/";

/// "Open in browser": the page the pane shows, as the normal portal. The pane's pages are in the portal's app mode
/// (`?app=opentakeoff`, kept for the session: only Explore models, My models, Team and Billing); the browser gets
/// `?app=off`, so it shows the whole portal. The one-time sign-in link the pane opened with is used up: its portal home
/// instead. The app's theme stays with the app.
pub fn browser_url(current: &Url) -> Url {
    let mut url = current.clone();
    if url.path().starts_with(SIGN_IN_LINK_PATH) {
        url.set_path("/ka/");
        url.set_query(None);
        url.set_fragment(None);
    }
    let keep: Vec<(String, String)> = url
        .query_pairs()
        .filter(|(k, _)| k != "app" && k != "theme")
        .map(|(k, v)| (k.into_owned(), v.into_owned()))
        .collect();
    url.set_query(None);
    url.query_pairs_mut().extend_pairs(keep.iter().map(|(k, v)| (k.as_str(), v.as_str()))).append_pair("app", "off");
    url
}

/// What to do with a navigation inside the pane.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Nav {
    /// Stay in the pane.
    Allow,
    /// Open in the system browser; the pane stays where it is.
    External,
    /// Do nothing.
    Deny,
}

/// The platform's origin as a URL (scheme, host, port; no path).
pub fn platform_origin(env: Option<&str>) -> Url {
    let from = |v: &str| Url::parse(v.trim()).ok().filter(|u| matches!(u.scheme(), "http" | "https") && u.host_str().is_some());
    env.and_then(from).or_else(|| from(DEFAULT_PLATFORM)).map(origin_of).expect("the default platform URL parses")
}

fn origin_of(mut url: Url) -> Url {
    url.set_path("/");
    url.set_query(None);
    url.set_fragment(None);
    let _ = url.set_username("");
    let _ = url.set_password(None);
    url
}

fn same_origin(a: &Url, b: &Url) -> bool {
    a.scheme() == b.scheme() && a.host_str() == b.host_str() && a.port_or_known_default() == b.port_or_known_default()
}

/// The portal page that holds the card form: only while the pane shows it do Stripe and the issuer's pages stay inside.
pub fn is_billing_page(current: Option<&Url>, platform: &Url) -> bool {
    current.map(|c| same_origin(c, platform) && (c.path() == "/ka/billing" || c.path().starts_with("/ka/billing/"))).unwrap_or(false)
}

/// Single-sign-on providers refuse embedded browsers (Google blocks them outright): always the system browser.
fn is_identity_provider(host: &str) -> bool {
    const HOSTS: [&str; 6] = ["accounts.google.com", "login.microsoftonline.com", "login.live.com", "appleid.apple.com", "github.com", "login.microsoft.com"];
    HOSTS.iter().any(|h| host == *h || host.ends_with(&format!(".{h}")))
}

/// Where may a navigation inside the pane go? `current` is the portal page the pane shows (the card form's frames
/// navigate on their own, so the pane cannot tell a frame from the page: the billing page is the context that matters).
pub fn navigation(url: &Url, platform: &Url, app_port: u16, current: Option<&Url>) -> Nav {
    match url.scheme() {
        "http" | "https" => {
            let host = url.host_str().unwrap_or("");
            if same_origin(url, platform) {
                Nav::Allow
            } else if url.scheme() == "http"
                && host == "127.0.0.1"
                && app_port != 0
                && url.port() == Some(app_port)
                && url.path() == CALLBACK_PATH
            {
                Nav::Allow
            } else if is_billing_page(current, platform) && !is_identity_provider(host) {
                // the card form: Stripe's hosts, and the issuer's 3-D Secure page (any https host, in Stripe's frame);
                // a loopback http host is allowed here only so a stand-in bank can be tested, never the app's own port
                let loopback_other_port = url.scheme() == "http" && matches!(host, "localhost" | "127.0.0.1") && url.port() != Some(app_port);
                if url.scheme() == "https" || loopback_other_port { Nav::Allow } else { Nav::External }
            } else {
                Nav::External
            }
        }
        "mailto" => Nav::External,
        "about" if url.as_str() == "about:blank" => Nav::Allow,
        _ => Nav::Deny,
    }
}

/// A rectangle in the window's coordinates (CSS pixels of the page that asked).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Rect {
    pub x: f64,
    pub y: f64,
    pub w: f64,
    pub h: f64,
}

/// The page's own viewport (`innerWidth` x `innerHeight`, CSS pixels) when it measured the pane's box.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Viewport {
    pub w: f64,
    pub h: f64,
}

/// Where the pane goes in the app webview's own frame (`view`: its width and height in logical pixels), from the box the
/// page measured (`rect`, relative to the page's viewport) and that viewport.
///
/// The page's viewport is not always the whole webview: on macOS a window whose content view runs under the title bar
/// (Tauri's default `TitleBarStyle::Visible` sets `NSFullSizeContentViewWindowMask`) has WebKit inset the page below the
/// title bar, so the page's y = 0 is the title bar's height (28 pt) below the webview's top while the pane is placed from
/// the webview's top. Measured from the page's top, the pane then covered the page's slim bar (Back / Reload / Open in
/// browser) by exactly the title bar's height (macOS test build, 2026-11-25). The difference between the webview's height
/// and the page's is that top inset; it is added to y. Only when the two agree on the width (the page is drawn 1:1, no
/// zoom, not caught mid-resize) and the inset is plausible (under 200 px): anything else is a passing state the page's
/// next measurement corrects, and the box is used as measured.
pub fn in_view(rect: Rect, viewport: Option<Viewport>, view: Option<(f64, f64)>) -> Rect {
    let (Some(page), Some((view_w, view_h))) = (viewport, view) else { return rect };
    if (view_w - page.w).abs() >= 2.0 {
        return rect;
    }
    let inset = view_h - page.h;
    if inset >= 1.0 && inset < 200.0 {
        Rect { y: rect.y + inset, ..rect }
    } else {
        rect
    }
}

/// The cookie that carries the pane's proof to the platform's one-time sign-in link (see [`valid_proof`]).
pub const PROOF_COOKIE: &str = "ka_pane_proof";

/// The pane's proof that the app minted the sign-in link it is about to open: a random secret from the app's server
/// (`POST /api/portal/open` answers `proof`; the platform got only its SHA-256 when the link was minted). The shell hands it
/// to the platform as a cookie (`PROOF_COOKIE`, only on `SIGN_IN_LINK_PATH`, HttpOnly, two minutes), which no other site can
/// set in a browser, so the platform skips its "Continue as ...?" step only for the app's own pane. URL-safe base64, 32-128
/// characters; anything else is ignored.
pub fn valid_proof(value: &str) -> bool {
    (32..=128).contains(&value.len()) && value.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
}

#[derive(Debug, Clone, PartialEq)]
pub enum Command {
    /// Show the pane over `rect`; load `url` when it is not what the pane already shows (`load` = the page wants a
    /// fresh navigation even to the same address). `proof`: see [`valid_proof`].
    Show { url: String, rect: Rect, viewport: Option<Viewport>, load: bool, proof: Option<String> },
    Bounds(Rect, Option<Viewport>),
    Hide,
    Back,
    Reload,
    /// Open the page the pane is showing in the system browser.
    External,
}

fn number(value: Option<&str>, min: f64, max: f64) -> Option<f64> {
    let n: f64 = value?.parse().ok()?;
    (n.is_finite() && n >= min && n <= max).then_some(n)
}

fn rect(get: &dyn Fn(&str) -> Option<String>) -> Option<Rect> {
    Some(Rect {
        x: number(get("x").as_deref(), -50_000.0, 50_000.0)?,
        y: number(get("y").as_deref(), -50_000.0, 50_000.0)?,
        w: number(get("w").as_deref(), 1.0, 50_000.0)?,
        h: number(get("h").as_deref(), 1.0, 50_000.0)?,
    })
}

/// `vw` and `vh`, when the page sent them (an older page does not: the box is then used as measured).
fn viewport(get: &dyn Fn(&str) -> Option<String>) -> Option<Viewport> {
    Some(Viewport { w: number(get("vw").as_deref(), 1.0, 50_000.0)?, h: number(get("vh").as_deref(), 1.0, 50_000.0)? })
}

/// Read a command from the navigation's query. A `show` whose `url` is not on the platform origin (or not http(s))
/// is refused, so the page can only ever put the platform in the pane.
pub fn parse_command(url: &Url, platform: &Url) -> Option<Command> {
    if url.path() != COMMAND_PATH {
        return None;
    }
    let pairs: Vec<(String, String)> = url.query_pairs().map(|(k, v)| (k.into_owned(), v.into_owned())).collect();
    let get = |name: &str| pairs.iter().find(|(k, _)| k == name).map(|(_, v)| v.clone());
    match get("op")?.as_str() {
        "show" => {
            let target = Url::parse(&get("url")?).ok()?;
            if !matches!(target.scheme(), "http" | "https") || !same_origin(&target, platform) {
                return None;
            }
            let proof = get("proof").filter(|p| valid_proof(p));
            Some(Command::Show { url: target.to_string(), rect: rect(&get)?, viewport: viewport(&get), load: get("load").as_deref() == Some("1"), proof })
        }
        "bounds" => Some(Command::Bounds(rect(&get)?, viewport(&get))),
        "hide" => Some(Command::Hide),
        "back" => Some(Command::Back),
        "reload" => Some(Command::Reload),
        "external" => Some(Command::External),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn u(s: &str) -> Url {
        Url::parse(s).unwrap()
    }

    fn platform() -> Url {
        platform_origin(Some("https://portal.example.test"))
    }

    #[test]
    fn the_portal_origin_stays_in_the_pane_everything_else_leaves_or_is_refused() {
        let p = platform();
        let page = u("https://portal.example.test/ka/models/");
        let nav = |s: &str| navigation(&u(s), &p, 4000, Some(&page));
        assert_eq!(nav("https://portal.example.test/ka/models/"), Nav::Allow);
        assert_eq!(nav("https://portal.example.test:443/ka/"), Nav::Allow, "the default port is the same origin");
        // the app's OAuth return, only on the app's own port and path
        assert_eq!(nav("http://127.0.0.1:4000/auth/callback?code=x&state=y"), Nav::Allow);
        assert_eq!(nav("http://127.0.0.1:4000/projects"), Nav::External, "the app's other pages are not for the pane");
        assert_eq!(nav("http://127.0.0.1:4001/auth/callback"), Nav::External, "another local port");
        assert_eq!(navigation(&u("http://127.0.0.1:4000/auth/callback"), &p, 0, Some(&page)), Nav::External, "server stopped");
        // off the billing page nothing of Stripe's loads in the pane, nor Google, Microsoft, docs or look-alike hosts
        for external in [
            "https://js.stripe.com/v3/", "https://checkout.stripe.com/c/pay/cs_test_1", "https://hooks.stripe.com/3d_secure_2/x",
            "https://accounts.google.com/o/oauth2/v2/auth", "https://login.microsoftonline.com/common/oauth2/authorize",
            "https://portal.example.test.evil.test/ka/", "http://portal.example.test/ka/", "https://portal.example.test@evil.test/",
            "https://docs.example.test/billing", "mailto:help@example.test",
        ] {
            assert_eq!(nav(external), Nav::External, "{external}");
        }
        for refused in ["file:///etc/passwd", "javascript:alert(1)", "data:text/html,x", "tauri://localhost/index.html", "blob:https://portal.example.test/x", "ftp://portal.example.test/"] {
            assert_eq!(nav(refused), Nav::Deny, "{refused}");
        }
        assert_eq!(nav("about:blank"), Nav::Allow);
    }

    #[test]
    fn on_the_billing_page_stripe_and_the_issuers_3d_secure_pages_stay_inside() {
        let p = platform();
        for billing in ["https://portal.example.test/ka/billing/", "https://portal.example.test/ka/billing", "https://portal.example.test/ka/billing/invoices/"] {
            assert!(is_billing_page(Some(&u(billing)), &p), "{billing}");
        }
        for other in ["https://portal.example.test/ka/", "https://portal.example.test/ka/billingx/", "https://evil.test/ka/billing/", "http://portal.example.test/ka/billing/"] {
            assert!(!is_billing_page(Some(&u(other)), &p), "{other}");
        }
        assert!(!is_billing_page(None, &p));
        let page = u("https://portal.example.test/ka/billing/");
        let nav = |s: &str| navigation(&u(s), &p, 4000, Some(&page));
        // Stripe's own hosts, embedded Checkout, and the invoice PDF hosts
        for inside in [
            "https://js.stripe.com/v3/elements-inner-payment.html", "https://m.stripe.network/inner.html", "https://hooks.stripe.com/3d_secure_2/hosted?merchant=x",
            "https://checkout.stripe.com/c/pay/cs_test_1", "https://api.stripe.com/v1/payment_intents", "https://pay.stripe.com/invoice/x/pdf", "https://files.stripe.com/links/x",
            // the card issuer's challenge page: any https host (Stripe frames js -> hooks -> the bank)
            "https://secure.bank.example/acs/challenge", "https://3ds.issuer-two.example.test/authenticate?id=1",
        ] {
            assert_eq!(nav(inside), Nav::Allow, "{inside}");
        }
        // still never: single sign-on pages, a plain-http host (the bank is https), the app's own pages, non-web schemes
        assert_eq!(nav("https://accounts.google.com/o/oauth2/v2/auth"), Nav::External);
        assert_eq!(nav("https://login.microsoftonline.com/common/oauth2/authorize"), Nav::External);
        assert_eq!(nav("http://secure.bank.example/acs"), Nav::External);
        assert_eq!(nav("http://127.0.0.1:4000/projects"), Nav::External);
        assert_eq!(nav("http://localhost:9999/ka/3ds-challenge"), Nav::Allow, "a stand-in bank on another local port (tests)");
        assert_eq!(nav("javascript:alert(1)"), Nav::Deny);
        // and leaving the billing page takes the Stripe allowance with it
        let team = u("https://portal.example.test/ka/team/");
        assert_eq!(navigation(&u("https://js.stripe.com/v3/"), &p, 4000, Some(&team)), Nav::External);
    }

    #[test]
    fn the_platform_comes_from_the_environment_or_the_production_default() {
        assert_eq!(platform_origin(None).as_str(), "https://app.kentucky-ai.com/");
        assert_eq!(platform_origin(Some("")).as_str(), "https://app.kentucky-ai.com/");
        assert_eq!(platform_origin(Some("not a url")).as_str(), "https://app.kentucky-ai.com/");
        assert_eq!(platform_origin(Some("javascript:alert(1)")).as_str(), "https://app.kentucky-ai.com/");
        assert_eq!(platform_origin(Some("http://127.0.0.1:8766/some/path?x=1")).as_str(), "http://127.0.0.1:8766/");
    }

    #[test]
    fn open_in_browser_is_the_normal_portal_never_the_used_up_sign_in_link() {
        let open = |s: &str| browser_url(&u(s)).to_string();
        assert_eq!(open("https://portal.example.test/ka/billing/"), "https://portal.example.test/ka/billing/?app=off");
        assert_eq!(open("https://portal.example.test/ka/?app=opentakeoff&theme=dark#extensions"), "https://portal.example.test/ka/?app=off#extensions");
        assert_eq!(open("https://portal.example.test/ka/models/?x=1&app=opentakeoff"), "https://portal.example.test/ka/models/?x=1&app=off");
        assert_eq!(open("https://portal.example.test/user/app-sign-in/tok3n/?app=opentakeoff&theme=light&lang=fr"), "https://portal.example.test/ka/?app=off");
    }

    #[test]
    fn commands_are_parsed_and_only_the_platform_can_be_shown() {
        let p = platform();
        let cmd = |q: &str| parse_command(&u(&format!("http://127.0.0.1:4000{COMMAND_PATH}?{q}")), &p);
        let rect = Rect { x: 240.0, y: 96.5, w: 900.0, h: 600.0 };
        assert_eq!(
            cmd("op=show&url=https%3A%2F%2Fportal.example.test%2Fka%2F&x=240&y=96.5&w=900&h=600"),
            Some(Command::Show { url: "https://portal.example.test/ka/".into(), rect, viewport: None, load: false, proof: None })
        );
        assert!(matches!(cmd("op=show&url=https%3A%2F%2Fportal.example.test%2Fka%2F&x=0&y=0&w=1&h=1&load=1"), Some(Command::Show { load: true, .. })));
        assert_eq!(cmd("op=bounds&x=1&y=2&w=3&h=4"), Some(Command::Bounds(Rect { x: 1.0, y: 2.0, w: 3.0, h: 4.0 }, None)));
        // the page's viewport, and the pane's proof (only a well-formed one)
        let proof = "pR00f_-".repeat(6);
        assert_eq!(
            cmd(&format!("op=show&url=https%3A%2F%2Fportal.example.test%2Fka%2F&x=240&y=96.5&w=900&h=600&vw=1440&vh=844&load=1&proof={proof}")),
            Some(Command::Show {
                url: "https://portal.example.test/ka/".into(),
                rect,
                viewport: Some(Viewport { w: 1440.0, h: 844.0 }),
                load: true,
                proof: Some(proof.clone()),
            })
        );
        for bad in ["short", "has%20space%20in%20it%20and%20is%20long%20enough%20to%20pass", "a%2Fb%2Fc%2Fd%2Fe%2Ff%2Fg%2Fh%2Fi%2Fj%2Fk%2Fl%2Fm%2Fn%2Fo%2Fp%2Fq"] {
            assert!(matches!(cmd(&format!("op=show&url=https%3A%2F%2Fportal.example.test%2F&x=0&y=0&w=1&h=1&proof={bad}")), Some(Command::Show { proof: None, .. })), "{bad}");
        }
        assert_eq!(cmd("op=bounds&x=1&y=2&w=3&h=4&vw=800&vh=600"), Some(Command::Bounds(Rect { x: 1.0, y: 2.0, w: 3.0, h: 4.0 }, Some(Viewport { w: 800.0, h: 600.0 }))));
        assert_eq!(cmd("op=bounds&x=1&y=2&w=3&h=4&vw=800"), Some(Command::Bounds(Rect { x: 1.0, y: 2.0, w: 3.0, h: 4.0 }, None)), "half a viewport is none");
        assert_eq!(cmd("op=hide"), Some(Command::Hide));
        assert_eq!(cmd("op=back"), Some(Command::Back));
        assert_eq!(cmd("op=reload"), Some(Command::Reload));
        assert_eq!(cmd("op=external"), Some(Command::External));
        // refused: another site, a script, a bad or missing number, an unknown or missing op
        assert_eq!(cmd("op=show&url=https%3A%2F%2Fevil.test%2F&x=0&y=0&w=1&h=1"), None);
        assert_eq!(cmd("op=show&url=javascript%3Aalert(1)&x=0&y=0&w=1&h=1"), None);
        assert_eq!(cmd("op=show&url=file%3A%2F%2F%2Fetc%2Fpasswd&x=0&y=0&w=1&h=1"), None);
        assert_eq!(cmd("op=show&url=https%3A%2F%2Fportal.example.test%2F&x=0&y=0&w=0&h=10"), None, "an empty pane");
        assert_eq!(cmd("op=show&url=https%3A%2F%2Fportal.example.test%2F&x=NaN&y=0&w=1&h=1"), None);
        assert_eq!(cmd("op=bounds&x=1&y=2&w=inf&h=4"), None);
        assert_eq!(cmd("op=bounds&x=1&y=2"), None);
        assert_eq!(cmd("op=format-disk"), None);
        assert_eq!(cmd(""), None);
        assert_eq!(parse_command(&u("http://127.0.0.1:4000/projects?op=hide"), &p), None, "only the command path");
    }

    #[test]
    fn the_pane_sits_below_the_bar_when_macos_insets_the_page_under_the_title_bar() {
        // The Marketplace page: a 52 px header, then the 45 px bar; the pane's box starts at 97 and runs to the bottom.
        let measured = Rect { x: 252.0, y: 97.0, w: 1188.0, h: 747.0 };
        // macOS, full-size content view: the app webview is the whole 1440 x 872 content view (title bar included), WebKit
        // insets the page by the 28 pt title bar, so the page's viewport is 1440 x 844. The pane goes 28 pt lower, exactly
        // below the bar (it covered all but the top 17 px of the bar before), and keeps its size.
        let placed = in_view(measured, Some(Viewport { w: 1440.0, h: 844.0 }), Some((1440.0, 872.0)));
        assert_eq!(placed, Rect { x: 252.0, y: 125.0, w: 1188.0, h: 747.0 });
        assert_eq!(placed.y + placed.h, 872.0, "and ends at the window's bottom edge");
        // after a resize and with the sidebar collapsed (a 64 px rail): the same inset, the new box
        let placed = in_view(Rect { x: 64.0, y: 97.0, w: 1136.0, h: 603.0 }, Some(Viewport { w: 1200.0, h: 700.0 }), Some((1200.0, 728.0)));
        assert_eq!(placed, Rect { x: 64.0, y: 125.0, w: 1136.0, h: 603.0 });
        // Windows, Linux, macOS full screen or a plain title bar: the page is the whole webview, nothing moves
        assert_eq!(in_view(measured, Some(Viewport { w: 1440.0, h: 844.0 }), Some((1440.0, 844.0))), measured);
        // a fractional display scale rounds the webview's size: under a pixel is no inset
        assert_eq!(in_view(measured, Some(Viewport { w: 1440.0, h: 844.0 }), Some((1440.4, 844.6))), measured);
        // as measured: no viewport (an older page), no webview size, a zoomed page or one caught mid-resize (widths differ),
        // a page taller than its webview, an implausible inset
        assert_eq!(in_view(measured, None, Some((1440.0, 872.0))), measured);
        assert_eq!(in_view(measured, Some(Viewport { w: 1440.0, h: 844.0 }), None), measured);
        assert_eq!(in_view(measured, Some(Viewport { w: 1309.0, h: 767.0 }), Some((1440.0, 844.0))), measured);
        assert_eq!(in_view(measured, Some(Viewport { w: 1440.0, h: 900.0 }), Some((1440.0, 872.0))), measured);
        assert_eq!(in_view(measured, Some(Viewport { w: 1440.0, h: 500.0 }), Some((1440.0, 872.0))), measured);
    }

    #[test]
    fn a_proof_is_url_safe_and_long_enough() {
        assert!(valid_proof(&"A".repeat(43)));
        assert!(valid_proof("abcdefghijklmnopqrstuvwxyz-_0123456789ABCDEFG"));
        assert!(!valid_proof(&"A".repeat(31)));
        assert!(!valid_proof(&"A".repeat(129)));
        for bad in ["abcdefghijklmnopqrstuvwxyz0123456789; Path=/", "abcdefghijklmnopqrstuvwxyz0123456789=====", "abcdefghijklmnopqrstuvwxyz 0123456789ABCD"] {
            assert!(!valid_proof(bad), "{bad}");
        }
    }
}
