//! Linux only: lay the portal pane over the app's page.
//!
//! Tauri puts every child webview of a window into one vertical `gtk::Box` and ignores its position, so on Linux the
//! pane would sit *below* the app instead of over its content area. Here the app's webview and the pane go into a
//! `gtk::Overlay`: the app fills it, the pane is an overlay child placed with margins and a size (the page's own
//! coordinates, CSS pixels = GTK logical pixels). Everything here runs on the GTK main thread (inside `with_webview`).

use gtk::prelude::*;
use std::cell::RefCell;

thread_local! {
    // GTK widgets are not Send: the app's webview widget is kept here, on the GTK main thread, between two `with_webview` calls.
    static APP_WIDGET: RefCell<Option<gtk::Widget>> = const { RefCell::new(None) };
}

/// Remember the app's own webview widget (call inside `with_webview` of the app's webview).
pub fn remember_app(app_view: &gtk::Widget) {
    APP_WIDGET.with(|w| *w.borrow_mut() = Some(app_view.clone()));
}

/// [`overlay`] with the remembered app widget (call inside `with_webview` of the pane).
pub fn overlay_remembered(pane: &gtk::Widget) {
    if let Some(app_view) = APP_WIDGET.with(|w| w.borrow().clone()) {
        overlay(&app_view, pane);
    }
}

/// Put `app_view` and `pane` into one overlay, in the box that held them. Safe to call once per pane.
pub fn overlay(app_view: &gtk::Widget, pane: &gtk::Widget) {
    let Some(parent) = app_view.parent().and_then(|p| p.downcast::<gtk::Box>().ok()) else { return };
    if pane.parent().map(|p| p.is::<gtk::Overlay>()).unwrap_or(false) {
        return;
    }
    let layer = gtk::Overlay::new();
    parent.remove(app_view);
    if pane.parent().is_some() {
        if let Some(old) = pane.parent().and_then(|p| p.downcast::<gtk::Container>().ok()) {
            old.remove(pane);
        }
    }
    layer.add(app_view);
    layer.add_overlay(pane);
    layer.set_overlay_pass_through(pane, false);
    pane.set_halign(gtk::Align::Start);
    pane.set_valign(gtk::Align::Start);
    parent.pack_start(&layer, true, true, 0);
    layer.show_all();
}

/// Place the pane: `x`, `y` from the overlay's top-left, `w` by `h`, and show it.
pub fn place(pane: &gtk::Widget, x: f64, y: f64, w: f64, h: f64) {
    pane.set_margin_start(x.round().max(0.0) as i32);
    pane.set_margin_top(y.round().max(0.0) as i32);
    pane.set_size_request(w.round().max(1.0) as i32, h.round().max(1.0) as i32);
    pane.show();
}
